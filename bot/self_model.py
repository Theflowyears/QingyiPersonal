"""她自己的「认知账本」：事件、经历、信念、承诺、目标、行动。

这是《人格内核路线》阶段 0 和 1 的落地：

  阶段 0（统一证据）
    · 真实发生过的事有稳定 ID，重复观察不会记成两件事；
    · 人物有稳定身份（QQ → person），话题主体和收件人是两个字段；
    · 每一个对外动作都留一条账：为什么产生、发给谁、到哪一步了；
    · 「发出」「Bot 接受」「对方看到」必须分开写 —— 发出请求不等于送达。

  阶段 1（自传体记忆）
    · 经历 / 信念 / 承诺 / 目标彼此关联，而不是几串短文本；
    · 信念只能「修订」，不能覆盖：修订必须带理由和证据；
    · 能回答「什么改变了你的想法」—— 答案来自修订记录与真实事件；
    · 旧档案保守迁移：来源标 legacy、时间未知就留空，不补造生平。

设计边界（对应路线文档第 3.2 节）：
    本模块是状态/事实的**唯一写入者**。LLM 只能通过这里的显式 API 提交候选，
    不能直接写「发生过什么 / 我已完成 / 我的人格变了」。

不用图数据库：对象少、关系浅，SQLite 的关联表足够，而且可断点回放。
"""
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

from cognition_schema import SCHEMA as _SCHEMA

ACTION_STATES = ("proposed", "authorized", "generated", "submitted",
                 "accepted", "failed", "unknown")
# 收到回执只能从「已提交」往前走；不允许 failed 反过来变 accepted 这种幽灵复活
_ALLOWED = {
    "proposed": {"authorized", "failed", "unknown"},
    "authorized": {"generated", "failed", "unknown"},
    "generated": {"submitted", "failed", "unknown"},
    "submitted": {"accepted", "failed", "unknown"},
    "accepted": set(),
    "failed": set(),
    "unknown": set(),
}


def _db_path():
    root = os.getenv("PERSONA_DATA_DIR") or os.path.join(
        os.getenv("DATA_DIR", "./data"), "persona")
    return os.path.join(root, "cognition.db")


# ── 只读连接：单次召回内复用，结束即关 ──────────────────────────
# 实测（本机 cognition.db，20 次读）：逐次「开+读+关」832ms，单连接复用 43.7ms，
# 相差 19 倍。代价几乎全在 close()——连接一旦真正读过库，关闭时就要处理
# WAL 收尾（connect+close 6.4ms，connect+读+close 41.6ms）。
# 记忆召回每轮要开 3 个只读连接（retrieval_beliefs / tool_receipts /
# retrieval_events），光开关就 ~125ms。
#
# 但**不能**长持连接：test_ripple_paths 的
# test_the_full_readonly_pipeline_rewrites_no_asset 断言只读流水线结束后
# 目录里只有 cognition.db，不得留下 -wal/-shm（X15：读路径不许产出资产）。
# 长持连接会让旁路文件一直存在。所以改成「作用域内复用」：
# memory_runtime.recall() 用 ro_session() 包住整轮，3 次查询共用一个连接，
# 退出时照常关闭，旁路文件随之收尾。
#
# 安全性：WAL 下连接处于自动提交、且我们从不跨语句持有读事务，
# 所以复用期间每条 SELECT 仍能看到最新提交。
_ro_local = threading.local()


class _RoConn:
    """只读连接的薄包装：会话内 close() 变成空操作，真实连接由 ro_session 关闭。

    调用方（14 处）仍按原来的习惯写 `finally: c.close()`，无需逐个改动。
    """

    __slots__ = ("_conn",)

    def __init__(self, conn):
        self._conn = conn

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)


@contextmanager
def ro_session():
    """在一次召回内复用同一个只读连接；退出时关闭，旁路文件随之收尾。

    可嵌套（内层直接复用外层连接）；账本不存在时不建立任何连接。
    RO_SESSION=0 熔断：退回逐次开关，行为与改动前完全一致。
    """
    if getattr(_ro_local, "conn", None) is not None:
        yield
        return
    if os.getenv("RO_SESSION", "1").strip().lower() in ("0", "off", "false"):
        yield
        return
    path = _db_path()
    conn = _ro_db_fresh(path) if os.path.isfile(path) else None
    _ro_local.conn = conn
    try:
        yield
    finally:
        _ro_local.conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _ro_db():
    """只读连接：账本不存在返回 None，绝不隐式建库建表（X15，V01-D1）。

    用 query_only 而不是 mode=ro：WAL 库的只读 URI 连接关闭时无法做 checkpoint，
    会留下 -wal/-shm 旁路文件；query_only 同样禁止一切写，且保持原有收尾行为。

    在 ro_session() 作用域内返回会话连接（close 为空操作）；否则照旧新开一条。
    """
    shared = getattr(_ro_local, "conn", None)
    if shared is not None:
        return _RoConn(shared)
    return _ro_db_fresh(_db_path())


def _ro_db_fresh(path):
    if not os.path.isfile(path):
        return None
    conn = sqlite3.connect(path, timeout=8)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        # 与写路径同一把锁：只读连接也要挂上 WAL，同样会碰 -shm。
        with _SETUP_LOCK:
            try:
                import db_tune
                db_tune.apply_pragmas(conn, readonly=True)
            except Exception:
                pass
        return conn
    except BaseException:
        conn.close()
        raise


# 建连初始化必须串行。
# 实测（Python 3.14.0 / SQLite 3.50.4，本机 cognition.db，8 线程 × 25 轮 = 200 次事务）：
#   现状每条连接各自跑 journal_mode=WAL + executescript(_SCHEMA)  → 25/200 失败
#   只在首次设 WAL（cached_wal）                                  → 23/200 失败
#   建连初始化加锁串行（setup_lock）                               →  0/200 失败，且更快
# 失败形态是 `sqlite3.OperationalError: attempt to write a readonly database`，
# 出现在 BEGIN IMMEDIATE。根因不是 pragma 本身（cached_wal 证明跳过它无效），
# 而是 WAL 模式下多条连接并发初始化时争抢 -shm 旁路文件，个别连接会退化成只读视图。
# 这条并发写入路径正是 test_core_contract_regression 的 ConcurrencyIdempotencyTests
# 在守的契约；它一旦失败会级联到 test_stage0_contracts 与 test_qingyi_preflight。
#
# 只锁「建连初始化」这一小段，事务本身仍然并发；实测总耗时反而从 2636ms 降到 2228ms
# ——并发 DDL 互相抢锁的开销比排队本身更贵。
_SETUP_LOCK = threading.RLock()
_TOKEN_INDEXED_PATHS = set()
_SCHEMA_READY = {}


def _file_dev_ino(path):
    try:
        st = os.stat(path)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


def _tokenize_for_index(text):
    try:
        import text_tokens
        if text_tokens._JIEBA.get("tried"):
            return sorted({w for w in text_tokens.tokens(text) if len(w) >= 2})
        t = str(text or "")
        out = set()
        for seg in text_tokens._CJK_RE.findall(t):
            for k in range(len(seg) - 1):
                bg = seg[k:k + 2]
                if bg:
                    out.add(bg)
        for w in text_tokens._LATIN_RE.findall(t):
            out.add(w.lower())
        return sorted(out)
    except Exception:
        return []


def _payload_index_text(payload):
    if isinstance(payload, str):
        return payload
    if isinstance(payload, dict):
        parts = [str(payload.get("text") or "")]
        for k, v in payload.items():
            if k != "text" and isinstance(v, str) and k not in ("evidence_origin", "tool", "run_id"):
                parts.append(v)
        return " ".join(p for p in parts if p)
    return str(payload or "")


def _index_event_tokens(conn, event_id, payload_obj):
    toks = _tokenize_for_index(_payload_index_text(payload_obj))
    if toks:
        conn.executemany(
            "INSERT OR IGNORE INTO event_tokens(token, event_id) VALUES(?, ?)",
            [(t, event_id) for t in toks],
        )


def _index_belief_tokens(conn, belief_id, proposition, *, replace=False):
    if replace:
        conn.execute("DELETE FROM belief_tokens WHERE belief_id=?", (belief_id,))
    toks = _tokenize_for_index(proposition)
    if toks:
        conn.executemany(
            "INSERT OR IGNORE INTO belief_tokens(token, belief_id) VALUES(?, ?)",
            [(t, belief_id) for t in toks],
        )


def _ensure_token_indexes(conn, path=""):
    tag = str(path or "")
    if tag and tag in _TOKEN_INDEXED_PATHS:
        return
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key='token_index_v1'"
        ).fetchone()
        if row and row["value"] == "1":
            if tag:
                _TOKEN_INDEXED_PATHS.add(tag)
            return
        ev_rows = conn.execute(
            "SELECT id, payload FROM event WHERE kind IN ('group_message', 'private_message')"
        ).fetchall()
        ev_pairs = []
        for er in ev_rows:
            payload = _uj(er["payload"], {})
            for tok in _tokenize_for_index(_payload_index_text(payload)):
                ev_pairs.append((tok, er["id"]))
        if ev_pairs:
            conn.executemany(
                "INSERT OR IGNORE INTO event_tokens(token, event_id) VALUES(?, ?)",
                ev_pairs,
            )
        bel_rows = conn.execute("SELECT id, proposition FROM belief").fetchall()
        bel_pairs = []
        for br in bel_rows:
            for tok in _tokenize_for_index(br["proposition"]):
                bel_pairs.append((tok, br["id"]))
        if bel_pairs:
            conn.executemany(
                "INSERT OR IGNORE INTO belief_tokens(token, belief_id) VALUES(?, ?)",
                bel_pairs,
            )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('token_index_v1', '1') "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
        )
        conn.commit()
        if tag:
            _TOKEN_INDEXED_PATHS.add(tag)
    except Exception:
        pass


def _has_token_index(conn):
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_tokens'"
        ).fetchone()
        if not tbl:
            return False
        row = conn.execute(
            "SELECT value FROM meta WHERE key='token_index_v1'"
        ).fetchone()
        return bool(row and row["value"] == "1")
    except Exception:
        return False


def _db():
    path = _db_path()
    norm = os.path.normcase(os.path.abspath(path))
    cur_id = _file_dev_ino(path)
    if cur_id is None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=8)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=8000")
        if cur_id is None or _SCHEMA_READY.get(norm) != cur_id:
            with _SETUP_LOCK:
                cur_id = _file_dev_ino(path)
                if cur_id is None or _SCHEMA_READY.get(norm) != cur_id:
                    try:
                        conn.execute("PRAGMA journal_mode=WAL")
                    except sqlite3.OperationalError:
                        # 冷账本转 WAL 需要独占；撞上别的连接持写锁时保持现有日志模式
                        # 继续写，不能把这条观察立刻丢掉（V01-D4）。
                        pass
                    conn.executescript(_SCHEMA)
                    _ensure_token_indexes(conn, path)
                    _SCHEMA_READY[norm] = _file_dev_ino(path)
        # 读取加速：pragma + 复合索引（见 db_tune 模块头注释的实测数据）。
        # 失败一律忽略——加速不能成为写账本的前置条件。
        try:
            import db_tune
            db_tune.apply_pragmas(conn)
            db_tune.ensure_indexes(conn, key=path)
        except Exception:
            pass
        return conn
    except BaseException:
        conn.close()
        raise


def _sha(*parts):
    raw = "|".join(str(p or "") for p in parts)
    return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:14]


def _now(ts=None):
    return float(ts or time.time())


def _j(v):
    return json.dumps(v, ensure_ascii=False)


def _uj(s, default):
    try:
        got = json.loads(s or "")
        return got if isinstance(got, type(default)) else default
    except Exception:
        return default


# ── 人物 ──────────────────────────────────────────
def person_ref(qq):
    """Return the ledger ID without writing a person row."""
    q = str(qq or "").strip()
    return "per_" + _sha(q) if q.isdigit() else ""


def person_id(qq, alias=""):
    """QQ 号 → 稳定人物 ID。同一个人换了群名片，ID 不变。"""
    q = str(qq or "").strip()
    pid = person_ref(q)
    if not pid:
        return ""
    now = _now()
    try:
        c = _db()
        row = c.execute("SELECT aliases FROM person WHERE id=?", (pid,)).fetchone()
        aliases = _uj(row["aliases"], []) if row else []
        a = str(alias or "").strip()[:40]
        if a and a not in aliases:
            aliases = (aliases + [a])[-8:]
        c.execute(
            "INSERT INTO person(id,qq,aliases,first_seen,last_seen) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET aliases=excluded.aliases, last_seen=excluded.last_seen",
            (pid, q, _j(aliases), now, now))
        c.commit()
        c.close()
    except Exception as e:
        print("[认知] 人物写入失败 " + type(e).__name__, flush=True)
    return pid


def person_aliases(qq):
    pid = person_id(qq)
    if not pid:
        return []
    try:
        c = _db()
        row = c.execute("SELECT aliases FROM person WHERE id=?", (pid,)).fetchone()
        c.close()
        return _uj(row["aliases"], []) if row else []
    except Exception:
        return []


# ── 事件 ──────────────────────────────────────────
def record_event(kind, ts=None, session="", actor_qq="", topic_qq="",
                 source="", visibility="private", payload=None, dedupe=""):
    """记一件真实发生过的事。同一个 dedupe 键重复提交只算一次。

    dedupe 的用处：群里同一条消息被三条路径看到、N 次重试读到同一个工具结果，
    都不该变成多份「证据」——那会让信念凭空变牢固。
    """
    k = str(kind or "").strip()[:24]
    if not k:
        return ""
    dk = str(dedupe or "").strip()[:160] or None
    now = _now()
    occurred = now if ts is None else float(ts)
    eid = "evt_" + _sha(k, dedupe or occurred, session, actor_qq, topic_qq)
    try:
        c = _db()
        if dk:
            row = c.execute("SELECT id FROM event WHERE dedupe=?", (dk,)).fetchone()
            if row:
                c.close()
                return row["id"]
        c.execute(
            "INSERT OR IGNORE INTO event(id,kind,ts,session,actor_qq,topic_qq,"
            "source,visibility,payload,dedupe,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (eid, k, occurred, str(session or "")[:80],
             person_id(actor_qq), person_id(topic_qq),
             str(source or "")[:24], str(visibility or "private")[:12],
             _j(payload or {}), dk, now))
        if k in ("group_message", "private_message"):
            _index_event_tokens(c, eid, payload or {})
        c.commit()
        c.close()
        return eid
    except Exception as e:
        print("[认知] 事件写入失败 " + type(e).__name__, flush=True)
        return ""


_TOOL_STATUS_UNSET = object()
_TOOL_EVIDENCE_ORIGIN = ContextVar("tool_evidence_origin", default=None)
_TOOL_OUTCOMES = {"success": True, "failure": False, "unknown": None}


@contextmanager
def tool_evidence_context(evidence_origin):
    """验证任务用 with tool_evidence_context('verification')；线程池须传播上下文。"""
    if evidence_origin not in ("live", "verification"):
        raise ValueError("evidence_origin must be live or verification")
    token = _TOOL_EVIDENCE_ORIGIN.set(evidence_origin)
    try:
        yield
    finally:
        _TOOL_EVIDENCE_ORIGIN.reset(token)


def record_tool_result(tool, ref, ok=_TOOL_STATUS_UNSET, *, session="", visibility="private",
                       reason="", ts=None, run_id=None, outcome=None, evidence_origin=None):
    """提交执行结果，不评估情绪。旧 bool 调用不变；未知必须显式 outcome='unknown'。

    显式来源 > ContextVar > 有分隔符的验证 session 前缀。工具名和执行 ID 去重，
    既不把同资源的两次执行合并，也不把同一次执行的重复观察当成新证据。
    """
    if outcome is None:
        if type(ok) is not bool:
            raise ValueError("tool result requires boolean ok or an explicit outcome")
        outcome = "success" if ok else "failure"
    if not isinstance(outcome, str) or outcome not in _TOOL_OUTCOMES:
        raise ValueError("outcome must be success, failure or unknown")
    status = _TOOL_OUTCOMES[outcome]
    if ok is not _TOOL_STATUS_UNSET and ok is not status:
        raise ValueError("ok conflicts with outcome")
    if evidence_origin is not None and evidence_origin not in ("live", "verification"):
        raise ValueError("evidence_origin must be live or verification")
    origin = evidence_origin or _TOOL_EVIDENCE_ORIGIN.get()
    if origin is None:
        verifying = re.match(r"^(?:verify|test|probe)(?:$|[:/_-])", str(session or ""), re.I)
        origin = "verification" if verifying else "live"
    import uuid
    execution = str(run_id or uuid.uuid4().hex)
    payload = {"tool": str(tool)[:24], "ok": status, "outcome": outcome,
               "ref": str(ref)[:80], "run_id": execution[:80], "reason": str(reason)[:80],
               "evidence_origin": origin}
    synthetic = origin == "verification"
    if synthetic:
        payload["synthetic"] = True
    eid = record_event(
        "tool_result", ts=ts, session=session,
        source="synthetic:tool" if synthetic else "tool_observation",
        visibility=visibility, payload=payload,
        dedupe="tool:" + _sha(_j([str(tool), execution])))
    if not synthetic and type(status) is bool:
        try:
            import affect_engine
            affect_engine.on_tool_result(tool, status, summary=ref, event_id=eid, now=ts)
        except Exception:
            pass
    return eid


def get_event(eid):
    try:
        c = _ro_db()
        if c is None:
            return None
        row = c.execute("SELECT * FROM event WHERE id=?", (str(eid),)).fetchone()
        c.close()
        return dict(row) if row else None
    except Exception:
        return None


# ── 经历 ──────────────────────────────────────────
def record_episode(summary, event_ids=(), ts=None, perspective="self",
                   is_legacy=False):
    """一段经历：她参与了什么、结果如何。必须挂真实事件。"""
    summ = str(summary or "").strip()
    if not summ:
        return ""
    eids = [str(x) for x in (event_ids or []) if str(x or "").strip()]
    if not eids and not is_legacy:
        # 没有事件支撑的「经历」就是编的，宁可不要
        print("[认知] 拒绝无事件支撑的经历: " + summ[:30], flush=True)
        return ""
    pid = "epi_" + _sha(summ[:60], _now(ts), ",".join(eids))
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO episode(id,ts,summary,event_ids,"
                  "perspective,is_legacy) VALUES(?,?,?,?,?,?)",
                  (pid, _now(ts), summ[:400], _j(eids),
                   str(perspective or "self")[:12], 1 if is_legacy else 0))
        c.commit()
        c.close()
        return pid
    except Exception as e:
        print("[认知] 经历写入失败 " + type(e).__name__, flush=True)
        return ""


# ── 信念：只能修订，不能覆盖 ────────────────────────
def add_belief(proposition, subject_qq="", confidence=None, source="",
               evidence=(), ts=None, is_legacy=False, spans=()):
    """写一条信念。给了 spans 就只挂 spans 里的事件。

    M02/X04：整理窗口读到 8 个事件不等于每条结论都有 8 份依据。逐命题 span
    存在时，belief_evidence 由 span 反推，整窗 evidence 一律忽略——否则
    「有事件号」又会被当成「有依据」。
    """
    prop = str(proposition or "").strip()
    if not prop:
        return ""
    bid = "bel_" + _sha(prop[:80], str(subject_qq or ""), _now(ts))
    now = _now(ts)
    rows = [s for s in (spans or []) if isinstance(s, dict) and s.get('event_id')]
    if rows:
        linked, seen = [], set()
        for span in rows:
            eid = str(span['event_id'])
            if eid not in seen:
                seen.add(eid)
                linked.append(eid)
    else:
        linked = [str(e) for e in (evidence or []) if e]
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO belief(id,proposition,subject_qq,"
                  "confidence,status,source,first_ts,last_ts,is_legacy) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  (bid, prop[:400], person_id(subject_qq),
                   None if confidence is None else float(confidence),
                   "active", str(source or "")[:24], now, now,
                   1 if is_legacy else 0))
        _index_belief_tokens(c, bid, prop[:400])
        for eid in linked:
            c.execute("INSERT OR IGNORE INTO belief_evidence"
                      "(belief_id,event_id,relation,weight,ts) "
                      "VALUES(?,?,?,?,?)", (bid, eid, "support", 1.0, now))
        # 证据 quote 不截断，与 offset 保持同一口径（V01-D2）。
        for span in rows:
            c.execute("INSERT OR IGNORE INTO claim_span"
                      "(belief_id,event_id,quote,span_start,span_end,source_revision,"
                      "match_kind,subject_ref,subject_basis,ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (bid, str(span['event_id']), str(span.get('quote') or ''),
                       int(span.get('span_start') or 0), int(span.get('span_end') or 0),
                       str(span.get('source_revision') or '')[:40],
                       str(span.get('match_kind') or 'model_quote')[:16],
                       str(span.get('subject_ref') or '')[:40],
                       str(span.get('subject_basis') or '')[:24], now))
        c.commit()
        c.close()
        return bid
    except Exception as e:
        print("[认知] 信念写入失败 " + type(e).__name__, flush=True)
        return ""


def quarantine_claim(restatement, kind="", reasons=(), evidence=(), subject_ref="",
                     source_session="", visibility="private", candidate_confidence=None,
                     decision="deferred", ts=None):
    """无依据或暂缓的命题留成隔离候选，不写进已核验信念（M02 / X05）。

    同一命题反复整理只留一条：dedupe 按文本+类型+判定，重复轮次不堆垃圾。
    """
    text = str(restatement or '').strip()
    if not text:
        return ''
    verdict = decision if decision in ('deferred', 'rejected') else 'deferred'
    key = _sha(text[:80], str(kind or ''), verdict)
    cid = 'clc_' + key
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO claim_candidate"
                  "(id,restatement,kind,subject_ref,decision,reasons,evidence,"
                  "source_session,visibility,candidate_confidence,state,created,dedupe) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, text[:400], str(kind or '')[:24], str(subject_ref or '')[:40],
                   verdict, _j([str(r) for r in (reasons or []) if r]),
                   _j([dict(e) for e in (evidence or []) if isinstance(e, dict)]),
                   str(source_session or '')[:80],
                   visibility if visibility in ('private', 'group', 'public') else 'private',
                   None if candidate_confidence is None else float(candidate_confidence),
                   'pending_review', _now(ts), key))
        c.commit()
        c.close()
        return cid
    except Exception as e:
        print("[认知] 隔离候选写入失败 " + type(e).__name__, flush=True)
        return ''


def belief_spans(belief_id):
    """一条信念的逐命题原句来源，供审计与检索复核。"""
    try:
        c = _db()
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM claim_span WHERE belief_id=? ORDER BY event_id,span_start",
            (str(belief_id),)).fetchall()]
        c.close()
        return rows
    except Exception:
        return []


def pending_claims(limit=50, state="pending_review"):
    try:
        c = _ro_db()
        if c is None:
            return []
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM claim_candidate WHERE state=? ORDER BY created DESC LIMIT ?",
            (str(state), int(limit))).fetchall()]
        c.close()
        return rows
    except Exception:
        return []


def _person_qq_map(refs):
    """只读把 per_* 反查成 raw QQ。查不到留空，绝不写 person 行（X13/X15）。"""
    wanted = sorted({r for r in refs if str(r).startswith('per_')})
    if not wanted:
        return {}
    try:
        c = _ro_db()
        if c is None:
            return {}
        rows = c.execute("SELECT id,qq FROM person WHERE id IN (%s)"
                         % ','.join('?' * len(wanted)), wanted).fetchall()
        c.close()
        return {str(r['id']): str(r['qq'] or '') for r in rows}
    except Exception:
        return {}


def _retrieval_terms(query, limit):
    import text_tokens

    # Keep the most specific terms stable across processes and Python hash seeds.
    return sorted((word for word in text_tokens.tokens(query) if len(word) >= 2),
                  key=lambda word: (-len(word), word))[:limit]


def retrieval_beliefs(limit=200, *, query="", strict=False):
    """只读取出当前有效信念及其逐命题原句，供统一检索适配器（R01）。

    不写账本、不建人物。撤回/失效的信念不返回；它的证据事件若被撤回，
    对应 span 也一并剔除——旧投影不许把已撤回的依据复活（X06）。
    """
    c = None
    try:
        c = _ro_db()
        if c is None:
            return []
        terms = []
        if query:
            terms = _retrieval_terms(query, 12)
        lim = max(0, int(limit))
        if terms and _has_token_index(c):
            total_row = c.execute("SELECT COUNT(*) FROM belief WHERE status='active'").fetchone()
            n_docs = max(1, int(total_row[0] if total_row else 1))
            ph = ",".join("?" * len(terms))
            df_rows = c.execute(
                "SELECT token, COUNT(*) AS df FROM belief_tokens WHERE token IN (" + ph + ") GROUP BY token",
                terms,
            ).fetchall()
            weights = [
                (r["token"], max(0.3, min(math.log(1.0 + n_docs / float(r["df"])), 4.0)))
                for r in df_rows if r["df"] > 0
            ]
            if not weights:
                beliefs = []
            else:
                qt_vals = ",".join(["(?, ?)"] * len(weights))
                sql = (
                    "WITH qt(tok, weight) AS (VALUES " + qt_vals + "), "
                    "matched AS ("
                    " SELECT bt.belief_id, COUNT(DISTINCT bt.token) AS hits, SUM(qt.weight) AS idf_score"
                    " FROM belief_tokens bt JOIN qt ON qt.tok=bt.token"
                    " GROUP BY bt.belief_id"
                    ") "
                    "SELECT b.* FROM matched m JOIN belief b ON b.id=m.belief_id "
                    "WHERE b.status='active' AND NOT EXISTS "
                    "(SELECT 1 FROM cognition_invalidation i WHERE i.kind='belief' AND i.object_id=b.id) "
                    "ORDER BY m.hits DESC, m.idf_score DESC, b.last_ts DESC LIMIT ?"
                )
                qparams = []
                for t, w in weights:
                    qparams.extend((t, w))
                qparams.append(lim)
                beliefs = [dict(r) for r in c.execute(sql, qparams).fetchall()]
        else:
            sql = ("SELECT b.* FROM belief b WHERE b.status='active' AND NOT EXISTS "
                   "(SELECT 1 FROM cognition_invalidation i WHERE i.kind='belief' "
                   " AND i.object_id=b.id)")
            params = []
            if terms:
                sql += (" AND (" + " OR ".join(
                    ["b.proposition LIKE ? ESCAPE '\\'"] * len(terms)) + ")")
                params.extend("%" + x.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                              for x in terms)
            sql += " ORDER BY b.last_ts DESC LIMIT ?"
            params.append(lim)
            beliefs = [dict(r) for r in c.execute(sql, params).fetchall()]
        # Batch bounded ID sets and resolve source visibility alongside retraction.
        # All supported spans and their live source event are read in one statement per batch.
        for offset in range(0, len(beliefs), 200):
            batch = {row['id']: row for row in beliefs[offset:offset + 200]}
            live = {bid: {} for bid in batch}
            spans = {bid: [] for bid in batch}
            has_refs = set()
            placeholders = ','.join('?' for _ in batch)
            evidence = c.execute(
                "SELECT b.belief_id,b.event_id,e.payload,e.session,e.visibility,e.actor_qq,"
                "s.belief_id AS span_belief,s.quote,s.span_start,s.span_end,s.source_revision,"
                "s.match_kind,s.subject_ref,s.subject_basis,s.ts "
                "FROM belief_evidence b "
                "LEFT JOIN event e ON e.id=b.event_id AND NOT EXISTS "
                "(SELECT 1 FROM evidence_retraction r WHERE r.event_id=b.event_id) "
                "LEFT JOIN claim_span s ON s.belief_id=b.belief_id AND s.event_id=b.event_id "
                "WHERE b.relation='support' AND b.belief_id IN (" + placeholders + ") "
                "ORDER BY b.belief_id,b.event_id,s.span_start", tuple(batch))
            for ref in evidence:
                bid, eid = ref['belief_id'], ref['event_id']
                has_refs.add(bid)
                if eid not in live[bid]:
                    payload = _uj(ref['payload'], {})
                    if (ref['payload'] is None or payload.get('synthetic')
                            or payload.get('evidence_origin') == 'verification'):
                        continue
                    live[bid][eid] = (ref['session'], ref['visibility'] or 'private', ref['actor_qq'])
                if ref['span_belief'] is not None:
                    span = {name: ref[name] for name in
                            ('belief_id', 'event_id', 'quote', 'span_start', 'span_end',
                             'source_revision', 'match_kind', 'subject_ref', 'subject_basis', 'ts')}
                    spans[bid].append(span)
            for bid, row in batch.items():
                sources = live[bid]
                scopes = sources.values()
                visibilities = {visibility for _, visibility, _ in scopes}
                actors = {actor for _, _, actor in scopes}
                row['evidence_event_ids'] = list(sources)
                row['evidence_spans'] = spans[bid]
                row['invalidated'] = not sources and bid in has_refs
                row['source_sessions'] = sorted({session for session, _, _ in scopes if session})
                row['source_actor'] = next(iter(actors)) if len(actors) == 1 else ''
                row['visibility'] = ('private' if not visibilities or 'private' in visibilities
                                     else 'group' if 'group' in visibilities else 'public')
        return beliefs
    except Exception:
        if strict:
            raise
        return []
    finally:
        if c is not None:
            c.close()


def retrieval_events(query, scopes, *, limit=80, as_of_time=None):
    terms = _retrieval_terms(query, 16)
    if not terms or not scopes:
        return []
    c=_ro_db()
    if c is None:
        return []
    try:
        scope_sql=' OR '.join(['e.session=?']*len(scopes))
        as_of = time.time() if as_of_time is None else float(as_of_time)
        lim = max(0, int(limit))
        if _has_token_index(c):
            total_row = c.execute(
                "SELECT COUNT(*) FROM event WHERE kind IN ('group_message','private_message')"
            ).fetchone()
            n_docs = max(1, int(total_row[0] if total_row else 1))
            ph = ",".join("?" * len(terms))
            df_rows = c.execute(
                "SELECT token, COUNT(*) AS df FROM event_tokens WHERE token IN (" + ph + ") GROUP BY token",
                terms,
            ).fetchall()
            weights = [
                (r["token"], max(0.3, min(math.log(1.0 + n_docs / float(r["df"])), 4.0)))
                for r in df_rows if r["df"] > 0
            ]
            if not weights:
                return []
            qt_vals = ",".join(["(?, ?)"] * len(weights))
            sql = (
                "WITH qt(tok, weight) AS (VALUES " + qt_vals + "), "
                "matched AS ("
                " SELECT et.event_id, COUNT(DISTINCT et.token) AS hits, SUM(qt.weight) AS idf_score"
                " FROM event_tokens et JOIN qt ON qt.tok=et.token"
                " GROUP BY et.event_id"
                ") "
                "SELECT e.* FROM matched m JOIN event e ON e.id=m.event_id "
                "WHERE (" + scope_sql + ") "
                "AND e.kind IN ('group_message','private_message') AND e.ts<=? "
                "AND NOT EXISTS (SELECT 1 FROM evidence_retraction r WHERE r.event_id=e.id) "
                "ORDER BY m.hits DESC, m.idf_score DESC, e.ts DESC LIMIT ?"
            )
            params = []
            for t, w in weights:
                params.extend((t, w))
            params.extend(list(scopes))
            params.extend([as_of, lim])
            rows = c.execute(sql, params).fetchall()
        else:
            scope_raw=' OR '.join(['session=?']*len(scopes))
            text_sql=' OR '.join(["payload LIKE ? ESCAPE '\\'"]*len(terms))
            params=list(scopes)+['%'+x.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%' for x in terms]
            params += [as_of, lim]
            rows=c.execute("SELECT e.* FROM event e WHERE ("+scope_raw+") AND ("+text_sql+") "
                           "AND kind IN ('group_message','private_message') AND ts<=? "
                           "AND NOT EXISTS (SELECT 1 FROM evidence_retraction r WHERE r.event_id=e.id) "
                           "ORDER BY ts DESC LIMIT ?",params).fetchall()
        result=[]
        for row in rows:
            item=dict(row);payload=_uj(item['payload'],{})
            if payload.get('synthetic') or payload.get('evidence_origin')=='verification':
                continue
            item['text']=str(payload.get('text') or '')
            result.append(item)
        return result
    finally:
        c.close()


def tool_receipts(tool, limit=400):
    """只读取出某个工具的真实执行回执：ref -> [event_id]（R01 用）。

    看图笔记这类资产本身不存来源 ID，它的依据是「哪次工具执行看到了它」，
    那条回执在认知库里。这里只做反查，不写账本。合成/验证样本与已撤回的
    观察一律不给：拿它们当来源等于让自检脚本冒充她的真实经历（X06）。
    """
    out = {}
    try:
        c = _ro_db()
        if c is None:
            return {}
        rows = c.execute(
            "SELECT e.id, e.payload FROM event e WHERE e.kind='tool_result' "
            "AND NOT EXISTS (SELECT 1 FROM evidence_retraction r WHERE r.event_id=e.id) "
            "ORDER BY e.created DESC LIMIT ?", (int(limit),)).fetchall()
        c.close()
        for row in rows:
            payload = _uj(row['payload'], {})
            if str(payload.get('tool') or '') != str(tool):
                continue
            if payload.get('synthetic') or payload.get('evidence_origin') != 'live':
                continue
            ref = str(payload.get('ref') or '')
            if ref:
                out.setdefault(ref, []).append(row['id'])
        return out
    except Exception:
        return {}


def source_window(event_ids, now=None):
    """把一轮整理读到的事件冻结成只读源记录（§20.3 的「本次冻结窗口」）。

    只读：不建人物、不写账本（X15 读路径不做隐式初始化）。event.actor_qq 列
    存的已经是 per_* 稳定 ID（X13），所以这里把它当 ref，再只读反查 raw QQ，
    两种身份形态都摆出来但不混用。她自己的回复是 action 不是 event，关于她
    自身行动的命题在这个窗口里拿不到原句，按规矩进隔离候选，等 M06/M07。
    """
    out, seen = [], set()
    for eid in (event_ids or []):
        key = str(eid or '').strip()
        if not key or key in seen:
            continue
        seen.add(key)
        event = get_event(key)
        if not event:
            continue
        payload = _uj(event['payload'], {})
        text = str(payload.get('text') or '')
        out.append({
            'event_id': event['id'], 'kind': event['kind'], 'text': text,
            'source_revision': _sha(text, event['created']),
            'occurred_at': event['ts'], 'session': event['session'],
            'visibility': event['visibility'],
            'actor_ref': str(event['actor_qq'] or ''),
            'topic_ref': str(event['topic_qq'] or ''),
            'synthetic': bool(payload.get('synthetic')) or payload.get('evidence_origin') == 'verification',
            'retracted': not evidence_valid('event', event['id']),
        })
    qq = _person_qq_map([r['actor_ref'] for r in out] + [r['topic_ref'] for r in out])
    for row in out:
        row['actor_qq'] = qq.get(row['actor_ref'], '')
        row['topic_qq'] = qq.get(row['topic_ref'], '')
    return out


def ingest_explicit_belief(event_id):
    """Only a literal, addressed, unquoted first-person preference; never inference."""
    event = get_event(event_id)
    if not event or event['kind'] not in ('private_message', 'group_message'):
        return ''
    payload = _uj(event['payload'], {})
    text = str(payload.get('text') or '').strip()
    if (not evidence_valid('event', event_id) or payload.get('addressed_to_self') is not True
            or payload.get('quoted') or payload.get('roleplay')
            or not re.fullmatch(r'我(?:喜欢|不喜欢)[^。！？?！\n“”"「」]{1,40}[。]? ', text + ' ')):
        return ''
    # The proposition reports what was said, not objective truth about the speaker.
    with _transaction() as c:
        prior = c.execute("SELECT belief_id FROM belief_evidence WHERE event_id=?", (event_id,)).fetchone()
        if prior:
            return prior['belief_id']
    with _transaction() as c:
        person = c.execute('SELECT qq FROM person WHERE id=?', (event['actor_qq'],)).fetchone()
    if not person:
        return ''
    return add_belief('对方明确自述：' + text, subject_qq=person['qq'],
                      source='explicit_self_report', evidence=[event_id], ts=event['ts'])


def add_evidence(belief_id, event_id, relation="support", weight=1.0, ts=None):
    rel = relation if relation in ("support", "contradict") else "support"
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO belief_evidence"
                  "(belief_id,event_id,relation,weight,ts) VALUES(?,?,?,?,?)",
                  (str(belief_id), str(event_id), rel, float(weight), _now(ts)))
        c.execute("UPDATE belief SET last_ts=? WHERE id=?", (_now(ts), str(belief_id)))
        c.commit()
        c.close()
        return True
    except Exception as e:
        print("[认知] 证据写入失败 " + type(e).__name__, flush=True)
        return False


def revise_belief(belief_id, new_text, reason="", evidence=(), confidence=None,
                  ts=None):
    """修订一条信念。旧文本进历史，绝不原地覆盖。

    这是「什么改变了你的想法」能回答得出来的唯一原因：
    变了什么、为什么变、依据哪几件事，都留在这里。
    """
    new = str(new_text or "").strip()
    if not new:
        return ""
    now = _now(ts)
    eids = [str(x) for x in (evidence or []) if str(x or "").strip()]
    try:
        c = _db()
        row = c.execute("SELECT * FROM belief WHERE id=?", (str(belief_id),)).fetchone()
        if not row:
            c.close()
            return ""
        rid = "brev_" + _sha(belief_id, now, new[:40])
        c.execute("INSERT INTO belief_revision(id,belief_id,old_text,new_text,"
                  "reason,event_ids,ts) VALUES(?,?,?,?,?,?,?)",
                  (rid, str(belief_id), str(row["proposition"]), new[:400],
                   str(reason or "")[:200], _j(eids), now))
        c.execute("UPDATE belief SET proposition=?, last_ts=?, confidence=?"
                  " WHERE id=?",
                  (new[:400], now,
                   None if confidence is None else float(confidence),
                   str(belief_id)))
        _index_belief_tokens(c, str(belief_id), new[:400], replace=True)
        for eid in eids:
            c.execute("INSERT OR IGNORE INTO belief_evidence"
                      "(belief_id,event_id,relation,weight,ts) VALUES(?,?,?,?,?)",
                      (str(belief_id), eid, "support", 1.0, now))
        c.commit()
        c.close()
        return rid
    except Exception as e:
        print("[认知] 信念修订失败 " + type(e).__name__, flush=True)
        return ""


def explain_belief(belief_id, limit=20):
    """这条想法现在是什么、改过几次、每次为什么、依据哪些事件。"""
    try:
        c = _db()
        b = c.execute("SELECT * FROM belief WHERE id=?", (str(belief_id),)).fetchone()
        if not b:
            c.close()
            return None
        ev = c.execute(
            "SELECT be.relation, be.weight, be.ts, e.id, e.kind, e.ts AS event_ts,"
            " e.payload, e.actor_qq, e.topic_qq FROM belief_evidence be "
            "JOIN event e ON e.id=be.event_id WHERE be.belief_id=? "
            "AND NOT EXISTS (SELECT 1 FROM evidence_retraction r WHERE r.event_id=e.id) "
            "ORDER BY be.ts DESC LIMIT ?", (str(belief_id), int(limit))).fetchall()
        rv = c.execute("SELECT * FROM belief_revision WHERE belief_id=? "
                       "ORDER BY ts", (str(belief_id),)).fetchall()
        c.close()
        return {"belief": dict(b),
                "evidence": [dict(x) for x in ev],
                "revisions": [dict(x) for x in rv],
                "changed_count": len(rv)}
    except Exception as e:
        print("[认知] 解释失败 " + type(e).__name__, flush=True)
        return None


# ── 承诺 ──────────────────────────────────────────
def add_commitment(to_qq, text, due_ts=None, evidence=(), ts=None):
    t = str(text or "").strip()
    if not t:
        return ""
    cid = "cmt_" + _sha(t[:60], str(to_qq or ""), _now(ts))
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO commitment(id,to_qq,text,due_ts,status,"
                  "created,event_ids) VALUES(?,?,?,?,?,?,?)",
                  (cid, person_id(to_qq), t[:300],
                   None if due_ts is None else float(due_ts), "open", _now(ts),
                   _j([str(x) for x in (evidence or []) if x])))
        c.commit()
        c.close()
        return cid
    except Exception as e:
        print("[认知] 承诺写入失败 " + type(e).__name__, flush=True)
        return ""


def close_commitment(cid, status="done", evidence=()):
    if status not in ("done", "withdrawn", "missed"):
        return False
    try:
        c = _db()
        eids = _uj((c.execute("SELECT event_ids FROM commitment WHERE id=?",
                              (str(cid),)).fetchone() or {"event_ids": "[]"})["event_ids"], [])
        eids += [str(x) for x in (evidence or []) if x]
        c.execute("UPDATE commitment SET status=?, closed=?, event_ids=? WHERE id=?",
                  (status, _now(), _j(eids[-20:]), str(cid)))
        c.commit()
        c.close()
        return True
    except Exception:
        return False


def open_commitments(limit=10):
    """只读返回当前 open 状态的承诺行；账本不存在时返回空列表且不隐式建库。"""
    c = _ro_db()
    if c is None:
        return []
    try:
        rows = c.execute(
            "SELECT * FROM commitment WHERE status='open' ORDER BY created DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        c.close()


def active_goals_ro(limit=10):
    """只读返回当前 active 状态的目标行；账本不存在时返回空列表且不隐式建库。"""
    c = _ro_db()
    if c is None:
        return []
    try:
        rows = c.execute(
            "SELECT * FROM goal WHERE status='active' ORDER BY created DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        c.close()


def recent_actions_ro(since_ts=0.0, limit=80):
    """只读返回最近发送动作行；账本不存在时返回空列表且不隐式建库。"""
    c = _ro_db()
    if c is None:
        return []
    try:
        rows = c.execute(
            "SELECT id, ts, kind, target_qq, visibility, status FROM action "
            "WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
            (float(since_ts), int(limit)),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        c.close()


def count_events_ro(since_ts=0.0):
    """只读统计指定时间以来的真实事件数量；账本不存在时返回 0。"""
    c = _ro_db()
    if c is None:
        return 0
    try:
        row = c.execute(
            "SELECT COUNT(*) FROM event WHERE ts >= ?",
            (float(since_ts),),
        ).fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0
    finally:
        c.close()


# ── 目标 ──────────────────────────────────────────
def add_goal(text, owner_qq="", motive="", origin="", success="",
             parent_event="", ts=None):
    t = str(text or "").strip()
    if not t:
        return ""
    gid = "gol_" + _sha(t[:60], str(owner_qq or ""), _now(ts))
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO goal(id,owner_qq,text,motive,origin,"
                  "success,status,parent_event,created) VALUES(?,?,?,?,?,?,?,?,?)",
                  (gid, person_id(owner_qq), t[:200], str(motive or "")[:200],
                   str(origin or "")[:40], str(success or "")[:200],
                   "active", str(parent_event or ""), _now(ts)))
        c.commit()
        c.close()
        return gid
    except Exception as e:
        print("[认知] 目标写入失败 " + type(e).__name__, flush=True)
        return ""


def close_goal(gid, status="done"):
    if status not in ("done", "abandoned", "blocked"):
        return False
    try:
        c = _db()
        c.execute("UPDATE goal SET status=?, closed=? WHERE id=?",
                  (status, _now(), str(gid)))
        c.commit()
        c.close()
        return True
    except Exception:
        return False


def active_goals(limit=10):
    try:
        c = _db()
        rows = c.execute("SELECT * FROM goal WHERE status='active' "
                         "ORDER BY created DESC LIMIT ?", (int(limit),)).fetchall()
        c.close()
        return [dict(r) for r in rows]
    except Exception:
        return []


# ── 行动与回执 ────────────────────────────────────
def record_action(kind, target_qq="", topic_qq="", visibility="private",
                  scope="", text="", reason="", goal_id="", evidence=(),
                  state="submitted", ts=None):
    """一条对外动作。默认状态就是 submitted —— 调到这里时消息已经发出去了。

    真正的「接受/失败」由回执另写，见 mark_action 与 _handle_api_reply。
    """
    st = state if state in ACTION_STATES else "submitted"
    aid = "act_" + _sha(kind, str(target_qq or ""), _now(ts), text[:40])
    now = _now(ts)
    try:
        c = _db()
        c.execute("INSERT INTO action(id,kind,goal_id,target_qq,topic_qq,"
                  "visibility,scope,text,state,reason,event_ids,echo,created,updated) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (aid, str(kind or "")[:24], str(goal_id or ""),
                   person_id(target_qq), person_id(topic_qq),
                   str(visibility or "private")[:12], str(scope or "")[:60],
                   str(text or "")[:400], st, str(reason or "")[:200],
                   _j([str(x) for x in (evidence or []) if x]), "", now, now))
        c.commit()
        c.close()
        return aid
    except Exception as e:
        print("[认知] 行动写入失败 " + type(e).__name__, flush=True)
        return ""


def latest_event_id(kind):
    """最近一条某类真实事件的 id（只读）。用作主动动作的生成触发证据。"""
    try:
        c = _db()
        row = c.execute("SELECT id FROM event WHERE kind=? ORDER BY created DESC LIMIT 1",
                        (str(kind),)).fetchone()
        c.close()
        return row["id"] if row else ""
    except Exception:
        return ""


def bind_action_echo(action_id, echo):
    try:
        c = _db()
        c.execute("UPDATE action SET echo=? WHERE id=?", (str(echo or "")[:80],
                                                          str(action_id)))
        c.commit()
        c.close()
        return True
    except Exception:
        return False


def mark_action(action_id, state, result="", source="onebot_receipt"):
    """按状态机推进。乱序/倒退的回执不写，避免「失败后又变成已送达」。

    source 说的是这条终态从哪来的：QQ 的回包是 onebot_receipt，
    她自己查证的结果是 tool_result。将来接审计时，这两种可信度不一样。
    """
    st = str(state or "")
    if not action_id or st not in ACTION_STATES:
        return False
    try:
        c = _db()
        row = c.execute("SELECT state FROM action WHERE id=?",
                        (str(action_id),)).fetchone()
        if not row:
            c.close()
            return False
        cur = str(row["state"])
        if st != cur and st not in _ALLOWED.get(cur, set()):
            print("[认知] 忽略越级回执 %s: %s -> %s" % (action_id, cur, st), flush=True)
            c.close()
            return False
        result_row = c.execute("SELECT scope, visibility, target_qq, topic_qq FROM action WHERE id=?",
                               (str(action_id),)).fetchone()
        now = _now()
        c.execute("UPDATE action SET state=?, updated=? WHERE id=?",
                  (st, now, str(action_id)))
        if st in ("accepted", "failed", "unknown"):
            eid = "evt_" + _sha("action_result", action_id, st)
            c.execute("INSERT OR IGNORE INTO event(id,kind,ts,session,actor_qq,topic_qq,"
                      "source,visibility,payload,dedupe,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (eid, "action_result", now, result_row["scope"], "",
                       result_row["topic_qq"], str(source or "onebot_receipt")[:24],
                       result_row["visibility"],
                       _j({"action_id": str(action_id), "state": st,
                           "result": str(result or "")[:80]}),
                       "receipt:" + str(action_id) + ":" + st, now))
        c.commit()
        c.close()
        return True
    except Exception:
        return False


def recent_accepted_dm(session, since, limit=12):
    connection = _ro_db()
    if connection is None:
        return []
    try:
        rows = connection.execute(
            "SELECT text,event_ids FROM action WHERE kind='dm' AND scope=? "
            "AND state='accepted' AND created>=? ORDER BY created DESC LIMIT ?",
            (session, since, limit),
        ).fetchall()
        return [{"text": row["text"], "event_ids": _uj(row["event_ids"], [])} for row in rows]
    finally:
        connection.close()


def action_by_echo(echo):
    try:
        c = _db()
        row = c.execute("SELECT * FROM action WHERE echo=?", (str(echo),)).fetchone()
        c.close()
        return dict(row) if row else None
    except Exception:
        return None


# ── 自我认识修订 ──────────────────────────────────
def attach_action_evidence(action_id, event_ids):
    """单一写入者：给已存在的动作补挂真实证据事件。只改 event_ids。"""
    ids = [str(x) for x in (event_ids or []) if str(x or "").strip()]
    try:
        c = _db()
        cur = c.execute("UPDATE action SET event_ids=? WHERE id=?",
                        (_j(ids), action_id))
        c.commit()
        c.close()
        return cur.rowcount > 0
    except Exception:
        return False


def note_self_view(text, reason="", evidence=(), ts=None):
    t = str(text or "").strip()
    if not t:
        return ""
    rid = "svr_" + _sha(t[:60], _now(ts))
    try:
        c = _db()
        c.execute("INSERT OR IGNORE INTO self_view_rev(id,ts,text,reason,event_ids)"
                  " VALUES(?,?,?,?,?)",
                  (rid, _now(ts), t[:200], str(reason or "")[:200],
                   _j([str(x) for x in (evidence or []) if x])))
        c.commit()
        c.close()
        return rid
    except Exception:
        return ""


def self_view_history(limit=20):
    try:
        c = _db()
        rows = c.execute("SELECT * FROM self_view_rev WHERE NOT EXISTS "
                         "(SELECT 1 FROM cognition_invalidation i WHERE "
                         "i.kind='self_view_rev' AND i.object_id=self_view_rev.id) "
                         "ORDER BY ts DESC LIMIT ?",
                         (int(limit),)).fetchall()
        c.close()
        return [dict(r) for r in rows]
    except Exception:
        return []


# ── 旧档案保守迁移 ────────────────────────────────
def import_legacy(rows, self_view="", dry_run=False):
    """把人格库里已有的条目搬进来，但**不假装知道它们是怎么来的**。

    旧条目只有「文本 + 写入时间」，没有当时的事件、也没有置信度。
    所以：
      · 时间用原记录的 ts，没有就 0（未知），不拿现在补；
      · 来源标 legacy，置信度留 None（不知道多可信）；
      · 不生成任何「经历」——没有事件支撑的经历是编的。
    幂等：用 meta 标记，重复调用不会翻倍。
    """
    try:
        c = _db()
        if not dry_run:
            done = c.execute("SELECT value FROM meta WHERE key='legacy_import_v1'").fetchone()
            if done:
                c.close()
                return {"ok": True, "skipped": True, "added": 0}
    except Exception:
        pass
    added = 0
    kind_map = {"facts": "fact", "likes": "preference", "dislikes": "preference",
                "curious": "curiosity", "experiences": "experience_text"}
    try:
        for r in (rows or []):
            text = str((r or {}).get("text") or "").strip()
            if not text:
                continue
            kind = kind_map.get(str((r or {}).get("kind") or ""), "legacy")
            ts = float((r or {}).get("ts") or 0) or None
            if kind == "experience_text":
                # 旧「经历」只有一句话，没有对应事件 —— 记为 legacy 事件本身，
                # 不当成已核实的经历
                added += 1
                if dry_run:
                    continue
                eid = record_event("legacy_note", ts=ts, source="legacy",
                                   payload={"text": text[:200], "kind": "experiences"},
                                   dedupe="legacy:exp:" + text[:80])
                if eid:
                    c2 = _db()
                    c2.execute("INSERT OR IGNORE INTO episode(id,ts,summary,"
                               "event_ids,perspective,is_legacy) VALUES(?,?,?,?,?,1)",
                               ("epi_" + _sha("legacy", text[:60]),
                                float(ts or 0), text[:400], _j([eid]), "self"))
                    c2.commit()
                    c2.close()
                continue
            added += 1
            if dry_run:
                continue
            add_belief(text, confidence=None, source="legacy",
                       is_legacy=True, ts=ts)
        if self_view and str(self_view).strip() and not dry_run:
            note_self_view(str(self_view).strip(), reason="legacy import",
                           ts=None)
        if not dry_run:
            c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                      ("legacy_import_v1", _j({"ts": time.time(), "added": added})))
            c.commit()
        c.close()
    except Exception as e:
        print("[认知] 迁移失败 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        return {"ok": False, "added": added, "error": type(e).__name__}
    return {"ok": True, "added": added, "skipped": False}


def _archive_text(text):
    return " ".join(str(text or "").split())


def backfill_legacy_provenance(rows=None, apply=False):
    """给旧信念登记「这句话出自哪条旧档案」，不伪造经历、不冒充支持。

    relation='origin' 只说明文本来源；它不把旧信念变成已验证事实，
    也不改 is_legacy/source/confidence。对不上档案的旧信念保持无证据，
    并在 meta 里留下名单，等以后找到真实来源再说。
    """
    if rows is None:
        import persona_store
        rows = persona_store.all_rows(with_ids=True)
    archive = []
    for row in (rows or []):
        text = _archive_text((row or {}).get("text"))
        if text:
            archive.append({"id": (row or {}).get("id"),
                            "kind": str((row or {}).get("kind") or ""),
                            "text": text,
                            "ts": float((row or {}).get("ts") or 0)})
    exact = {}
    for row in archive:
        exact.setdefault(row["text"], []).append(row)
    try:
        c = _db()
        beliefs = [dict(r) for r in c.execute(
            "SELECT id, proposition, first_ts FROM belief WHERE is_legacy=1 "
            "AND NOT EXISTS (SELECT 1 FROM belief_evidence be "
            "WHERE be.belief_id=belief.id) ORDER BY id")]
        c.close()
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "linked": 0,
                "unmatched": [], "dry_run": not apply}
    linked = matched = 0
    matched_ids, unmatched, multi, failed = [], [], [], []
    for belief in beliefs:
        target = _archive_text(belief.get("proposition"))
        candidates = exact.get(target) or [
            row for row in archive
            if len(target) >= 6 and row["text"].startswith(target)]
        if not candidates:
            unmatched.append(belief["id"])
            continue
        candidates.sort(key=lambda row: (
            row["ts"] if row["ts"] > 0 else float("inf"),
            row["id"] if isinstance(row["id"], int) else 0))
        if len(candidates) > 1:
            multi.append(belief["id"])
        if not apply:
            matched += 1
            matched_ids.append(belief["id"])
            continue
        row = candidates[0]
        ts = row["ts"] if row["ts"] > 0 else float(belief.get("first_ts") or 0)
        eid = record_event(
            "legacy_note", ts=ts, source="legacy_archive",
            payload={"text": row["text"][:200], "kind": row["kind"],
                     "archive": "persona.db#memory:%s" % row["id"]},
            dedupe="legacy:belief:" + belief["id"])
        if not eid:
            failed.append(belief["id"])
            continue
        try:
            with _transaction() as c2:
                c2.execute("INSERT OR IGNORE INTO belief_evidence"
                           "(belief_id,event_id,relation,weight,ts) VALUES(?,?,?,?,?)",
                           (belief["id"], eid, "origin", 1.0, ts))
        except Exception:
            failed.append(belief["id"])
            continue
        linked += 1
        matched_ids.append(belief["id"])
    if apply:
        try:
            with _transaction() as c3:
                total_origin = int(c3.execute(
                    "SELECT COUNT(DISTINCT belief_id) FROM belief_evidence "
                    "WHERE relation='origin'").fetchone()[0] or 0)
                c3.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                           ("legacy_provenance_v1", _j({
                               "ts": time.time(), "linked_this_run": linked,
                               "total_origin": total_origin,
                               "unmatched": unmatched, "multi": multi,
                               "failed": failed})))
        except Exception:
            pass
    return {"ok": not failed, "dry_run": not apply, "scanned": len(beliefs),
            "linked": matched if not apply else linked,
            "matched_ids": matched_ids, "unmatched": unmatched,
            "multi": multi, "failed": failed}


@contextmanager
def _transaction():
    """New controls fail loudly, roll back atomically, and always close."""
    c = _db()
    try:
        c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def revise_layer(layer, content, reason):
    """Append content-addressed state history, without enabling expression control."""
    if layer not in ('identity', 'boundary', 'personality', 'work_state'):
        raise ValueError('unknown cognition layer')
    if not str(reason).strip():
        raise ValueError('revision reason required')
    if isinstance(content, dict):
        if layer == 'personality' and content.get('self_view'):
            content = {**content, 'self_view': consumable_self_view(content['self_view'])}
        if layer == 'identity' and content.get('text'):
            content = {**content, 'text': consumable_identity(content['text'])}
    raw = _canonical(content)
    digest = hashlib.sha256((layer + '\n' + raw).encode('utf-8')).hexdigest()
    with _transaction() as c:
        previous = c.execute('SELECT content_hash FROM layer_revision WHERE layer=? '
                             'ORDER BY seq DESC LIMIT 1', (layer,)).fetchone()
        if previous and previous['content_hash'] == digest:
            return digest
        c.execute('INSERT INTO layer_revision(layer,content_hash,content,reason,ts) '
                  'VALUES(?,?,?,?,?)', (layer, digest, raw, str(reason), time.time()))
    return digest


def layer_history(layer, limit=20):
    with _transaction() as c:
        rows = [dict(r) for r in c.execute('SELECT * FROM layer_revision WHERE layer=? '
                                          'ORDER BY seq DESC LIMIT ?', (layer, int(limit)))]
    for row in rows:
        row['content'] = json.loads(row['content'])
    return rows


def record_consent(recipient, action, decision, reason):
    """Record an explicit scoped decision; friendliness is not consent."""
    import uuid
    if decision not in ('allow', 'deny') or not all(
            str(x).strip() for x in (recipient, action, reason)):
        raise ValueError('explicit recipient, action, decision and reason required')
    ident = 'consent_' + uuid.uuid4().hex
    with _transaction() as c:
        c.execute('INSERT INTO consent_record VALUES(?,?,?,?,?,?)',
                  (ident, str(recipient), str(action), decision, str(reason), time.time()))
    return ident


def revoke_consent(consent_id, reason):
    if not str(reason).strip():
        raise ValueError('revocation reason required')
    with _transaction() as c:
        if not c.execute('SELECT 1 FROM consent_record WHERE id=?', (consent_id,)).fetchone():
            return False
        c.execute('INSERT OR IGNORE INTO consent_revocation VALUES(?,?,?)',
                  (consent_id, str(reason), time.time()))
    return True


def consent_decision(recipient, action):
    with _transaction() as c:
        decisions = {r['decision'] for r in c.execute(
            'SELECT decision FROM consent_record s WHERE recipient=? AND action=? '
            'AND NOT EXISTS (SELECT 1 FROM consent_revocation r WHERE r.consent_id=s.id)',
            (str(recipient), str(action)))}
    return 'deny' if 'deny' in decisions else 'allow' if 'allow' in decisions else 'unknown'


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def prepare_outbox(logical_key, payload, parts=1):
    """Reserve immutable logical send intent. This does NOT authorize sending."""
    if not isinstance(logical_key, str) or not logical_key.strip():
        raise ValueError('logical key required')
    if type(parts) is not int or parts < 1:
        raise ValueError('positive part count required')
    raw = _canonical(payload)
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    with _transaction() as c:
        row = c.execute('SELECT * FROM action_outbox WHERE logical_key=?',
                        (logical_key,)).fetchone()
        if row:
            if row['digest'] != digest or row['parts'] != parts:
                raise ValueError('logical key payload conflict')
        else:
            c.execute('INSERT INTO action_outbox VALUES(?,?,?,?,?)',
                      (logical_key, digest, raw, parts, time.time()))
            c.executemany('INSERT INTO outbox_part(logical_key,part,state) VALUES(?,?,?)',
                          [(logical_key, n, 'pending') for n in range(parts)])
    return digest


def claim_outbox(logical_key, part=0):
    """Durably mark submitted BEFORE I/O. Ambiguous sends are never reclaimable."""
    with _transaction() as c:
        return c.execute("UPDATE outbox_part SET state='submitted' WHERE logical_key=? "
                         "AND part=? AND state='pending'", (logical_key, part)).rowcount == 1


def record_outbox_receipt(logical_key, part, state, receipt=''):
    if state not in ('accepted', 'failed', 'unknown'):
        raise ValueError('invalid receipt state')
    with _transaction() as c:
        row = c.execute('SELECT * FROM outbox_part WHERE logical_key=? AND part=?',
                        (logical_key, part)).fetchone()
        if not row:
            return False
        if row['state'] != 'submitted':
            return row['state'] == state and row['receipt'] == str(receipt)
        c.execute('UPDATE outbox_part SET state=?,receipt=? WHERE logical_key=? AND part=?',
                  (state, str(receipt), logical_key, part))
        return True


def get_outbox(logical_key):
    with _transaction() as c:
        row = c.execute('SELECT * FROM action_outbox WHERE logical_key=?',
                        (logical_key,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result['receipts'] = [dict(r) for r in c.execute(
            'SELECT * FROM outbox_part WHERE logical_key=? ORDER BY part', (logical_key,))]
    states = {r['state'] for r in result['receipts']}
    result['state'] = ('pending' if 'pending' in states else
                       'submitted' if 'submitted' in states else
                       next(iter(states)) if len(states) == 1 else 'partial')
    return result


def retract_evidence(event_id, reason):
    """Withdraw evidentiary use, never rewrite the original observation."""
    if not str(reason).strip():
        raise ValueError('retraction requires reason')
    with _transaction() as c:
        if not c.execute('SELECT 1 FROM event WHERE id=?', (event_id,)).fetchone():
            return False
        c.execute('INSERT OR IGNORE INTO evidence_retraction VALUES(?,?,?)',
                  (event_id, reason, time.time()))
        for kind in ('episode', 'commitment', 'self_view_rev', 'action'):
            for row in c.execute('SELECT id,event_ids FROM ' + kind).fetchall():
                if event_id in _uj(row['event_ids'], []):
                    c.execute('INSERT OR IGNORE INTO cognition_invalidation VALUES(?,?,?)',
                              (kind, row['id'], event_id))
        c.execute("UPDATE goal SET status='invalidated' WHERE parent_event=?", (event_id,))
        for row in c.execute('SELECT id FROM goal WHERE parent_event=?', (event_id,)):
            c.execute('INSERT OR IGNORE INTO cognition_invalidation VALUES(?,?,?)',
                      ('goal', row['id'], event_id))
        c.execute("UPDATE belief SET status='invalidated', confidence=NULL WHERE id IN "
                  "(SELECT belief_id FROM belief_evidence WHERE event_id=?)", (event_id,))
    # Append new consumed-state versions, never edit historical layer contents.
    # Repeating a retraction also repairs a previously interrupted refresh.
    for layer in ('personality', 'identity'):
        history = layer_history(layer, limit=1)
        if history:
            revise_layer(layer, history[0]['content'], 'evidence retraction')
    return True


def consumable_identity(text):
    text = str(text or '')
    with _transaction() as c:
        withdrawn = [r['text'] for r in c.execute(
            "SELECT s.text FROM self_view_rev s WHERE EXISTS (SELECT 1 FROM cognition_invalidation i "
            "WHERE i.kind='self_view_rev' AND i.object_id=s.id)")]
    # An identity summary is a derived aggregate: without field-level provenance
    # conservatively drop the aggregate rather than leave a partial assertion.
    return '' if any(view and view in text and not consumable_self_view(view)
                     for view in withdrawn) else text


def cognition_cache_token():
    """Retractions override stable daily caches, including persisted snapshots."""
    with _transaction() as c:
        rows = [tuple(r) for r in c.execute(
            'SELECT kind,object_id,event_id FROM cognition_invalidation ORDER BY kind,object_id,event_id')]
        rows.extend(tuple(r) for r in c.execute(
            'SELECT event_id,reason,ts FROM evidence_retraction ORDER BY event_id'))
    return hashlib.sha256(_canonical(rows).encode('utf-8')).hexdigest()


def consumable_self_view(text):
    """Keep raw metadata/history immutable; suppress withdrawn derived text on read/save.

    A later *valid* revision can justify the same text again. Merely restoring an
    old metadata/layer version cannot do so.
    """
    text = str(text or '')
    if not text:
        return text
    with _transaction() as c:
        rows = c.execute('SELECT id,event_ids FROM self_view_rev WHERE text=? ORDER BY rowid DESC',
                         (text,)).fetchall()
        invalid = {r['object_id'] for r in c.execute(
            "SELECT object_id FROM cognition_invalidation WHERE kind='self_view_rev'")}
        if any(row['id'] in invalid for row in rows):
            latest = rows[0]
            refs = _uj(latest['event_ids'], [])
            # A new empty revision is not recomputation from valid evidence.
            if latest['id'] in invalid or not refs or any(not c.execute(
                    'SELECT 1 FROM event WHERE id=? AND NOT EXISTS '
                    '(SELECT 1 FROM evidence_retraction WHERE event_id=event.id)',
                    (eid,)).fetchone() for eid in refs):
                return ''
    return text


def evidence_valid(kind, object_id):
    """Conservative invalidation marker; history remains available for audit."""
    # 纯读判定：走只读连接，缺库时没有任何有效证据（X15，V01-D1）。
    c = _ro_db()
    if c is None:
        return False
    try:
        if kind == 'event':
            return bool(c.execute('SELECT 1 FROM event WHERE id=? AND NOT EXISTS '
                                  '(SELECT 1 FROM evidence_retraction WHERE event_id=event.id)',
                                  (object_id,)).fetchone())
        if kind == 'belief':
            return bool(c.execute("SELECT 1 FROM belief WHERE id=? AND status='active'",
                                  (object_id,)).fetchone())
        if kind not in ('episode', 'commitment', 'self_view_rev', 'action', 'goal'):
            return False
        if not c.execute('SELECT 1 FROM ' + kind + ' WHERE id=?', (object_id,)).fetchone():
            return False
        return not bool(c.execute('SELECT 1 FROM cognition_invalidation WHERE kind=? '
                                 'AND object_id=?', (kind, object_id)).fetchone())
    finally:
        c.close()


def stats():
    out = {}
    try:
        c = _db()
        for t in ("person", "event", "episode", "belief", "commitment",
                  "goal", "action", "self_view_rev"):
            out[t] = c.execute("SELECT COUNT(*) n FROM %s" % t).fetchone()["n"]
        out["beliefs_legacy"] = c.execute(
            "SELECT COUNT(*) n FROM belief WHERE is_legacy=1").fetchone()["n"]
        out["actions_by_state"] = {
            r["state"]: r["n"] for r in c.execute(
                "SELECT state, COUNT(*) n FROM action GROUP BY state")}
        c.close()
    except Exception as e:
        out["error"] = type(e).__name__
    return out


# ── M06：单一认知写入事务（只新增，不改上面任何函数） ─────────────
def write_cognition_transaction(plan):
    """M06：在一个连接、一个 BEGIN IMMEDIATE 事务里写入多个认知对象。

    现有显式 API（add_belief/record_episode/…）各自开连接各自 commit，
    多对象写入中途失败会留下半条信念/半套证据。本函数是统一写入入口
    （cognition_writer.commit）的事务辅助：plan 里的对象要么全部落账，
    要么任一失败由 _transaction() 整体回滚。它不替代也不修改任何现有
    函数——旧写入器保持原样，改线接管是 M07/M08 的范围（§3.3 旁路建内核）。

    plan（dict，ts 加至少一个对象；未知键直接报错，不静默忽略）：
      ts         写入时间戳，同一事务所有行共用同一时间
      belief     {object_id, proposition, subject_ref, confidence, source, spans[]}
                 spans 必须非空：没有逐命题原句来源就不写已核验信念
                 （M02/X04）；belief_evidence 由 spans 反推，绝不收整窗事件。
      episode    {object_id, summary, event_ids[], perspective, ts(可选,发生时间)}
      commitment {object_id, to_qq, text, due_ts, event_ids[]}
      candidate  {restatement, kind, subject_ref, decision(deferred/rejected),
                  reasons[], evidence[], source_session, visibility,
                  candidate_confidence}

    幂等沿用现有口径：belief/episode/commitment 用 object_id 派生稳定 ID
    + INSERT OR IGNORE（与 episode/commitment/goal 的内容派生 ID 同一模式），
    同一候选重复提交不堆垃圾；claim_candidate 复用 quarantine_claim 的
    文本+类型+判定 dedupe 键，与旧路径写下的候选也互相去重。

    人物解析复用 person_id 的 SQL，但在事务内同一连接上执行：直接调
    person_id() 会开第二条连接，与 BEGIN IMMEDIATE 互相锁死。per_* 稳定
    ID 原样使用，不为它补建 person 行（X13/X15 的保守口径）。

    返回 {对象类型: id}。失败原样抛异常（此时已整体回滚）：沉默的写入
    路径视为故障，调用方必须能听见是哪一步关了门。
    """
    if not isinstance(plan, dict):
        raise ValueError('cognition plan must be a dict')
    known = ('belief', 'episode', 'commitment', 'candidate')
    if not any(plan.get(k) is not None for k in known):
        raise ValueError('cognition plan carries no object')
    for key in plan:
        if key not in known + ('ts',):
            raise ValueError('unknown cognition plan key: %s' % key)
    now = _now(plan.get('ts'))
    out = {}
    with _transaction() as c:
        def person(ref):
            # 与 person_id 相同的 upsert，但在本事务的连接上执行。
            ref = str(ref or '').strip()
            if ref.startswith('per_'):
                return ref
            if not ref.isdigit():
                return ''
            pid = 'per_' + _sha(ref)
            row = c.execute('SELECT aliases FROM person WHERE id=?', (pid,)).fetchone()
            aliases = _uj(row['aliases'], []) if row else []
            c.execute(
                'INSERT INTO person(id,qq,aliases,first_seen,last_seen) VALUES(?,?,?,?,?) '
                'ON CONFLICT(id) DO UPDATE SET aliases=excluded.aliases, last_seen=excluded.last_seen',
                (pid, ref, _j(aliases), now, now))
            return pid

        belief = plan.get('belief')
        if belief is not None:
            prop = str(belief.get('proposition') or '').strip()
            ident = str(belief.get('object_id') or '').strip()
            spans = [s for s in (belief.get('spans') or [])
                     if isinstance(s, dict) and s.get('event_id')]
            if not prop or not ident or not spans:
                raise ValueError('verified belief requires object_id, proposition and spans')
            bid = 'bel_' + _sha(ident)
            confidence = belief.get('confidence')
            c.execute("INSERT OR IGNORE INTO belief(id,proposition,subject_qq,"
                      "confidence,status,source,first_ts,last_ts,is_legacy) "
                      "VALUES(?,?,?,?,?,?,?,?,?)",
                      (bid, prop[:400], person(belief.get('subject_ref')),
                       None if confidence is None else float(confidence),
                       'active', str(belief.get('source') or '')[:24], now, now, 0))
            linked, seen = [], set()
            for span in spans:
                eid = str(span['event_id'])
                if eid not in seen:
                    seen.add(eid)
                    linked.append(eid)
            for eid in linked:
                c.execute("INSERT OR IGNORE INTO belief_evidence"
                          "(belief_id,event_id,relation,weight,ts) "
                          "VALUES(?,?,?,?,?)", (bid, eid, 'support', 1.0, now))
            # 证据 quote 不截断：offset 是全长口径，截了 quote 就成
            # 无法逐字复核的假证据（V01-D2）。
            for span in spans:
                c.execute("INSERT OR IGNORE INTO claim_span"
                          "(belief_id,event_id,quote,span_start,span_end,source_revision,"
                          "match_kind,subject_ref,subject_basis,ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (bid, str(span['event_id']), str(span.get('quote') or ''),
                           int(span.get('span_start') or 0), int(span.get('span_end') or 0),
                           str(span.get('source_revision') or '')[:40],
                           str(span.get('match_kind') or 'model_quote')[:16],
                           str(span.get('subject_ref') or '')[:40],
                           str(span.get('subject_basis') or '')[:24], now))
            out['belief'] = bid

        episode = plan.get('episode')
        if episode is not None:
            summ = str(episode.get('summary') or '').strip()
            ident = str(episode.get('object_id') or '').strip()
            eids = [str(x) for x in (episode.get('event_ids') or []) if str(x or '').strip()]
            if not summ or not ident or not eids:
                raise ValueError('episode requires object_id, summary and real events')
            pid = 'epi_' + _sha(ident)
            occurred = episode.get('ts')
            c.execute("INSERT OR IGNORE INTO episode(id,ts,summary,event_ids,"
                      "perspective,is_legacy) VALUES(?,?,?,?,?,?)",
                      (pid, now if occurred is None else float(occurred), summ[:400],
                       _j(eids), str(episode.get('perspective') or 'self')[:12], 0))
            out['episode'] = pid

        commitment = plan.get('commitment')
        if commitment is not None:
            text = str(commitment.get('text') or '').strip()
            ident = str(commitment.get('object_id') or '').strip()
            if not text or not ident:
                raise ValueError('commitment requires object_id and text')
            cid = 'cmt_' + _sha(ident)
            due = commitment.get('due_ts')
            c.execute("INSERT OR IGNORE INTO commitment(id,to_qq,text,due_ts,status,"
                      "created,event_ids) VALUES(?,?,?,?,?,?,?)",
                      (cid, person(commitment.get('to_qq')), text[:300],
                       None if due is None else float(due), 'open', now,
                       _j([str(x) for x in (commitment.get('event_ids') or []) if x])))
            out['commitment'] = cid

        candidate = plan.get('candidate')
        if candidate is not None:
            text = str(candidate.get('restatement') or '').strip()
            if not text:
                raise ValueError('candidate requires restatement')
            verdict = candidate.get('decision')
            if verdict not in ('deferred', 'rejected'):
                raise ValueError('candidate decision must be deferred or rejected')
            kind = str(candidate.get('kind') or '')[:24]
            key = _sha(text[:80], kind, verdict)
            cid = 'clc_' + key
            visibility = candidate.get('visibility')
            confidence = candidate.get('candidate_confidence')
            c.execute("INSERT OR IGNORE INTO claim_candidate"
                      "(id,restatement,kind,subject_ref,decision,reasons,evidence,"
                      "source_session,visibility,candidate_confidence,state,created,dedupe) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (cid, text[:400], kind, str(candidate.get('subject_ref') or '')[:40],
                       verdict, _j([str(r) for r in (candidate.get('reasons') or []) if r]),
                       _j([dict(e) for e in (candidate.get('evidence') or []) if isinstance(e, dict)]),
                       str(candidate.get('source_session') or '')[:80],
                       visibility if visibility in ('private', 'group', 'public') else 'private',
                       None if confidence is None else float(confidence),
                       'pending_review', now, key))
            out['candidate'] = cid
    return out


# ── M05：派生失效传播事务（只新增，不改上面任何函数） ─────────────
def write_invalidation_transaction(plan):
    """M05：修正记录 + 依赖边 + 失效状态 + epoch 推进，一个事务落账。

    计算在 invalidation_dag.propagate（纯函数）里完成；本函数只负责把
    计划原子写入：要么全部落账，要么整体回滚，绝不留下「写了失效表、
    epoch 没推进」或「推进了 epoch、快照没发布」的半截状态（§20.5 第5条）。

    plan（dict；未知键直接报错）：
      ts              写入时间戳
      expected_epoch  计算计划时读到的 epoch；与账本当前值不符立即拒绝
                      （乐观并发：两个提交撞车时后到者必须重算，不许
                      拿旧计划覆盖新失效）
      edges           新注册的 derived→source 边列表；逐条过环检查，
                      任何一条被拒就整体回滚
      corrections     correction() 产出的不可变记录；同 ID 幂等不重写
      propagation     propagate() 的完整计划；有 corrections 时必填，
                      且其 epoch 必须恰好等于 expected_epoch+1

    只注册边（无 corrections）不推进 epoch。返回 {epoch, edges_added,
    correction_ids, affected}。失败原样抛异常（此时已整体回滚）。
    """
    import invalidation_dag as dag
    if not isinstance(plan, dict):
        raise ValueError('invalidation plan must be a dict')
    known = ('ts', 'expected_epoch', 'edges', 'corrections', 'propagation')
    for key in plan:
        if key not in known:
            raise ValueError('unknown invalidation plan key: %s' % key)
    edges = [e for e in (plan.get('edges') or []) if isinstance(e, dict)]
    corrections = [c for c in (plan.get('corrections') or []) if isinstance(c, dict)]
    propagation = plan.get('propagation')
    if not edges and not corrections:
        raise ValueError('invalidation plan carries no edge or correction')
    if corrections and not isinstance(propagation, dict):
        raise ValueError('corrections require a propagation plan')
    now = _now(plan.get('ts'))
    with _transaction() as c:
        row = c.execute("SELECT value FROM meta WHERE key='validity_epoch'").fetchone()
        try:
            current = int(row['value']) if row else 0
        except (TypeError, ValueError):
            current = 0
        expected = plan.get('expected_epoch')
        if expected is None:
            if corrections:
                raise ValueError('corrections require expected_epoch')
            expected = current
        if int(expected) != current:
            raise ValueError('epoch_conflict: plan expected %s, ledger at %s'
                             % (expected, current))
        combined = [dict(r) for r in c.execute(
            'SELECT derived_id,source_id,derived_kind,source_kind,basis FROM derivation_edge')]
        for edge in edges:
            checked = dag.check_edge(combined, edge.get('derived_id'), edge.get('source_id'),
                                     edge.get('derived_kind', ''), edge.get('source_kind', ''))
            if not checked['ok']:
                raise ValueError('edge rejected: %s (%s -> %s)'
                                 % (checked['reason'], edge.get('derived_id'), edge.get('source_id')))
            combined.append(edge)
            c.execute('INSERT OR IGNORE INTO derivation_edge'
                      '(derived_id,source_id,derived_kind,source_kind,basis,ts) '
                      'VALUES(?,?,?,?,?,?)',
                      (str(edge.get('derived_id') or ''), str(edge.get('source_id') or ''),
                       str(edge.get('derived_kind') or '')[:24],
                       str(edge.get('source_kind') or '')[:24],
                       str(edge.get('basis') or '')[:40], now))
        for rec in corrections:
            if rec.get('kind') not in dag.CORRECTION_KINDS:
                raise ValueError('unknown correction kind: %s' % rec.get('kind'))
            if not str(rec.get('target_id') or '').strip() or not str(rec.get('reason') or '').strip():
                raise ValueError('correction requires target_id and reason')
            c.execute('INSERT OR IGNORE INTO correction_record'
                      '(id,kind,target_id,reason,scope,new_revision_id,ts) '
                      'VALUES(?,?,?,?,?,?,?)',
                      (str(rec.get('correction_id') or ''), rec['kind'],
                       str(rec['target_id']), str(rec['reason']),
                       str(rec.get('scope') or ''), str(rec.get('new_revision_id') or ''),
                       float(rec.get('ts') or now)))
        new_epoch = current
        affected = []
        if corrections:
            new_epoch = current + 1
            if int(propagation.get('epoch', -1)) != new_epoch:
                raise ValueError('propagation epoch mismatch: plan says %s, transaction would write %s'
                                 % (propagation.get('epoch'), new_epoch))
            for entry in (propagation.get('affected') or []):
                if not isinstance(entry, dict) or not str(entry.get('object_id') or '').strip():
                    raise ValueError('propagation entry requires object_id')
                if entry.get('status') not in dag.OBJECT_STATUSES:
                    raise ValueError('unknown object status: %s' % entry.get('status'))
                c.execute('INSERT INTO object_validity_state'
                          '(object_id,status,reasons,remaining_supports,revoked_scopes,epoch,updated) '
                          'VALUES(?,?,?,?,?,?,?) '
                          'ON CONFLICT(object_id) DO UPDATE SET status=excluded.status, '
                          'reasons=excluded.reasons, remaining_supports=excluded.remaining_supports, '
                          'revoked_scopes=excluded.revoked_scopes, epoch=excluded.epoch, '
                          'updated=excluded.updated',
                          (str(entry['object_id']), entry['status'],
                           _j([str(r) for r in (entry.get('reasons') or [])]),
                           _j([str(s) for s in (entry.get('remaining_supports') or [])]),
                           _j([str(s) for s in (entry.get('revoked_scopes') or [])]),
                           new_epoch, now))
                affected.append({'object_id': str(entry['object_id']), 'status': entry['status']})
            c.execute("INSERT INTO meta(key,value) VALUES('validity_epoch',?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(new_epoch),))
            snapshot = propagation.get('snapshot') or {}
            c.execute('INSERT OR IGNORE INTO invalidation_snapshot'
                      '(epoch,snapshot_id,correction_ids,payload,ts) VALUES(?,?,?,?,?)',
                      (new_epoch, str(snapshot.get('snapshot_id') or ''),
                       _j([str(x) for x in (snapshot.get('correction_ids') or [])]),
                       _j(snapshot), now))
    return {'epoch': new_epoch, 'edges_added': len(edges),
            'correction_ids': [str(r.get('correction_id') or '') for r in corrections],
            'affected': affected}
