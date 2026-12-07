"""Conversation histories, persisted summaries and group message cache."""

import asyncio
import ceylan_runtime
import json
import os
import re
import reply_review
import time
from collections import defaultdict
from collections import deque
from project_config import BOT_SELF_NAME
from . import settings as qq_settings


histories = defaultdict(lambda: deque(maxlen=qq_settings.MAX_HISTORY))


async def _novel_answer(answer, text, previous, messages, image_urls=False, long_output=False, call_model=None):
    from . import generation as qq_generation

    return await reply_review.novel_answer(
        answer, text, previous, messages, call_model=call_model or qq_generation.call_openclaw, long_output=long_output
    )


# 每个会话「最后一次真有话来去」的时刻。
# 单独记是因为面板上那个时间以前直接写 time.time()：任何一次落盘
# （别人聊完一句、巡群压缩、清死群）都会把**所有**会话刷成「刚刚」，
# 于是主人几天前那场对话也永远显示「1~13 分钟前」，而且每次点进去都不一样。
# 真实对话时间只能由「这个会话真的被追加了一轮」来更新。
_history_last_ts = {}


def touch_history(user_key, ts=None):
    """标记这个会话刚刚真的有过去/来话。别的会话不受影响。"""
    try:
        _history_last_ts[str(user_key)] = float(ts or time.time())
    except Exception:
        pass


# ===== 长期记忆：把旧对话压缩成摘要，突破 24 条上下文上限 =====
MEMORY_DIR = os.path.join(os.getenv("DATA_DIR", "./data"), "memory")
_DEFAULT_PRIVATE_MEMORY_FILE = os.path.join(MEMORY_DIR, "private_memory.json")
PRIVATE_MEMORY_FILE = _DEFAULT_PRIVATE_MEMORY_FILE
PRIVATE_MEMORY_COMPACT_AFTER = int(os.getenv("PRIVATE_MEMORY_COMPACT_AFTER", "12"))
PRIVATE_MEMORY_KEEP_RECENT = int(os.getenv("PRIVATE_MEMORY_KEEP_RECENT", "8"))
PRIVATE_MEMORY_MAX_CHARS = int(os.getenv("PRIVATE_MEMORY_MAX_CHARS", "800"))

private_memory_summary = defaultdict(str)


def _private_memory_path():
    if PRIVATE_MEMORY_FILE != _DEFAULT_PRIVATE_MEMORY_FILE:
        return PRIVATE_MEMORY_FILE
    return os.path.join(os.getenv("DATA_DIR", "./data"), "memory", "private_memory.json")


def _history_store_path():
    if HISTORY_STORE != _DEFAULT_HISTORY_STORE:
        return HISTORY_STORE
    return os.path.join(os.getenv("DATA_DIR", "./data"), "memory", "histories.json")


def _sync_pm_if_needed(conn, legacy_path):
    import memory_sqlite
    if memory_sqlite.legacy_is_newer(conn, "private_memory", legacy_path):
        try:
            with open(legacy_path, encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                conn.execute("DELETE FROM private_memories")
                now = time.time()
                conn.executemany(
                    "INSERT INTO private_memories(session_key, summary, updated) VALUES(?,?,?)",
                    [(str(k), str(v), now) for k, v in data.items()],
                )
            memory_sqlite.record_legacy_sync(conn, "private_memory", legacy_path)
            conn.commit()
        except Exception:
            pass


def _sync_histories_if_needed(conn, legacy_path):
    import memory_sqlite
    if memory_sqlite.legacy_is_newer(conn, "histories", legacy_path):
        try:
            with open(legacy_path, encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                conn.execute("DELETE FROM session_histories")
                for key, rec in data.items():
                    if not isinstance(rec, dict):
                        continue
                    kind, uid, gid = _history_kind(key)
                    conn.execute(
                        "INSERT INTO session_histories("
                        "session_key, kind, user_id, group_id, turns_json, updated, updated_source"
                        ") VALUES(?,?,?,?,?,?,?)",
                        (
                            str(key), str(rec.get("kind") or kind),
                            rec.get("user_id") if rec.get("user_id") is not None else uid,
                            rec.get("group_id") if rec.get("group_id") is not None else gid,
                            json.dumps(rec.get("turns") or [], ensure_ascii=False),
                            float(rec.get("updated") or 0.0),
                            str(rec.get("updated_source") or ""),
                        ),
                    )
            memory_sqlite.record_legacy_sync(conn, "histories", legacy_path)
            conn.commit()
        except Exception:
            pass


def sync_sqlite_from_legacy(data_dir=None):
    import memory_sqlite
    base = str(data_dir or os.getenv("DATA_DIR", "./data") or "./data")
    hist_path = os.path.join(base, "memory", "histories.json")
    pm_path = os.path.join(base, "memory", "private_memory.json")
    dbp = memory_sqlite.default_db_path(base)
    with memory_sqlite.rw_conn(dbp) as conn:
        if os.path.isfile(hist_path):
            _sync_histories_if_needed(conn, hist_path)
        if os.path.isfile(pm_path):
            _sync_pm_if_needed(conn, pm_path)


def load_private_memory():
    import memory_sqlite
    path = _private_memory_path()
    try:
        with memory_sqlite.rw_conn(memory_sqlite.db_path_for(path)) as conn:
            _sync_pm_if_needed(conn, path)
            rows = conn.execute("SELECT session_key, summary FROM private_memories").fetchall()
            for r in rows:
                private_memory_summary[str(r["session_key"])] = str(r["summary"] or "")
            if rows:
                print("[长期记忆] 已加载 %d 个会话摘要" % len(private_memory_summary), flush=True)
    except Exception as e:
        print("[长期记忆加载失败] " + str(e)[:100], flush=True)


def save_private_memory():
    import memory_sqlite
    path = _private_memory_path()
    try:
        snap = dict(private_memory_summary)
        with memory_sqlite.rw_conn(memory_sqlite.db_path_for(path)) as conn:
            _sync_pm_if_needed(conn, path)
            now = time.time()
            existing = {
                str(r["session_key"]): str(r["summary"] or "")
                for r in conn.execute("SELECT session_key, summary FROM private_memories").fetchall()
            }
            for k in list(existing):
                if k not in snap:
                    conn.execute("DELETE FROM private_memories WHERE session_key=?", (k,))
            for k, v in snap.items():
                val = str(v)
                if existing.get(k) != val:
                    conn.execute(
                        "INSERT INTO private_memories(session_key, summary, updated) VALUES(?,?,?) "
                        "ON CONFLICT(session_key) DO UPDATE SET summary=excluded.summary, updated=excluded.updated",
                        (str(k), val, now),
                    )
            conn.commit()
            if PRIVATE_MEMORY_FILE != _DEFAULT_PRIVATE_MEMORY_FILE:
                folder = os.path.dirname(path)
                if folder:
                    os.makedirs(folder, exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(snap, f, ensure_ascii=False)
                os.replace(tmp, path)
                memory_sqlite.record_legacy_sync(conn, "private_memory", path)
                conn.commit()
    except Exception as e:
        print("[长期记忆保存失败] " + str(e)[:100], flush=True)


async def compact_private_memory(key, force=False):
    from . import generation as qq_generation

    dq = histories.get(key)
    if not dq:
        return False
    turns = list(dq)
    if len(turns) < PRIVATE_MEMORY_COMPACT_AFTER and not force:
        return False
    keep = min(max(PRIVATE_MEMORY_KEEP_RECENT, 16), max(2, qq_settings.MAX_HISTORY - 4))
    if len(turns) <= keep:
        return False
    old_turns = turns[:-keep]
    new_turns = turns[-keep:]
    old_summary = (private_memory_summary.get(key) or "").strip()
    lines = []
    for role, content in old_turns:
        who = "用户" if role == "user" else BOT_SELF_NAME
        lines.append("%s：%s" % (who, str(content)[:300]))
    raw = "\n".join(lines)
    if not raw.strip():
        return False
    prompt = (
        "你是" + BOT_SELF_NAME + "的长期记忆整理器。把旧摘要和新对话合并成一份更新后的长期记忆。\n\n"
        "要求：\n"
        "1. 证据优先，只记有明确依据且长期有用的称呼/名字、身份职业、住处、家人宠物、喜恶、在做的事和期限、约定、梗；不确定不写。\n"
        "   用户自述按说话人归属；不同成员不可合并，不把他人的信息记到当前用户名下。\n"
        "   不把助手的猜测、计划、承诺、自称完成当作既成事实或工具成功；完成或成功须有独立结果证据。\n"
        "   引用、转述、玩笑、角色扮演不记为说话人的本人事实；约定须有当事人明确确认，未完成的不得写成已完成。\n"
        "   不把助手高频口癖提炼为用户偏好或强制表达指令，重复出现不等于用户认同。\n"
        "2. 删掉寒暄、临时情绪、重复内容。\n"
        "3. 不要编造没出现过的信息。\n"
        "4. 中文输出，控制在 " + str(PRIVATE_MEMORY_MAX_CHARS) + " 字以内，分条列出。\n"
        "5. 不要提模型、接口、后台这些内部实现。\n\n"
        "旧摘要：\n" + (old_summary if old_summary else "暂无") + "\n\n"
        "新对话：\n" + raw + "\n\n"
        "请输出更新后的长期记忆："
    )
    try:
        summary = await qq_generation.call_openclaw(
            [{"role": "user", "content": prompt}],
            max_tokens=600, timeout=120, chat_fast=True, internal=True
        )
        summary = (summary or "").strip()
        if not summary or len(summary) < 5:
            return False
        private_memory_summary[key] = summary[:PRIVATE_MEMORY_MAX_CHARS * 2]
        # 取"当下"的尾巴，而不是压缩请求发出前的快照 ——
        # 摘要那几秒里完全可能有新消息进来，用旧快照重建会把新轮次抹掉。
        live = list(dq)
        cut = 0
        for n in range(min(len(old_turns), len(live)), 0, -1):
            if live[:n] == old_turns[-n:]:
                cut = n
                break
        dq.clear()
        dq.extend(live[cut:])
        save_private_memory()
        save_histories()
        print("[长期记忆] " + key + " 已压缩（旧 " + str(len(old_turns)) + " 轮）", flush=True)
        return True
    except Exception as e:
        print("[长期记忆压缩失败] " + type(e).__name__ + ": " + str(e)[:100], flush=True)
        return False
# ===== 记忆重建请求（Web 面板点「重建」后由 bot 执行）=====
MEMORY_REQ_FILE = os.path.join(MEMORY_DIR, "rebuild_requests.json")
MEMORY_RESP_FILE = os.path.join(MEMORY_DIR, "rebuild_results.json")


async def process_memory_requests():
    """读取 Web 面板提交的重建请求，执行完写回结果。"""
    from . import memory_workers as qq_memory_workers

    try:
        if not os.path.isfile(MEMORY_REQ_FILE):
            return
        with open(MEMORY_REQ_FILE, encoding="utf-8") as f:
            reqs = json.load(f) or {}
        if not reqs:
            return
        results = {}
        if os.path.isfile(MEMORY_RESP_FILE):
            try:
                with open(MEMORY_RESP_FILE, encoding="utf-8") as f:
                    results = json.load(f) or {}
            except Exception:
                results = {}
        for rid, req in reqs.items():
            if rid in results:
                continue
            kind = req.get("kind")
            target = req.get("key") or req.get("group_id")
            ok = False
            try:
                if kind == "group" and target:
                    target = str(target).removeprefix("group-")
                    if target and target not in qq_settings.BLOCKED_GROUP_IDS:
                        ok = await qq_memory_workers.compact_group_memory_once(target, force=True)
                elif target:
                    ok = await compact_private_memory(target, force=True)
            except Exception as e:
                print("[记忆重建失败] " + str(e)[:120], flush=True)
            results[rid] = {"ok": ok, "ts": time.time(), "target": target}
        from safe_store import atomic_write_json, file_transaction
        with file_transaction(MEMORY_REQ_FILE):
            with open(MEMORY_REQ_FILE, encoding="utf-8") as f:
                pending = json.load(f) or {}
            if atomic_write_json(MEMORY_RESP_FILE, results):
                atomic_write_json(MEMORY_REQ_FILE, {k: v for k, v in pending.items() if k not in results})
    except Exception as e:
        print("[记忆请求处理异常] " + str(e)[:100], flush=True)


# ===== 对话记忆落盘（供 Web 面板查看每个人的私聊/群聊记忆）=====
_DEFAULT_HISTORY_STORE = os.path.join(os.getenv("DATA_DIR", "./data"), "memory", "histories.json")
HISTORY_STORE = _DEFAULT_HISTORY_STORE
HISTORY_SAVE_EVERY = 1  # 每条都写（消息量不大，保证面板实时可见）
_SAVED_HIST_SIG = {}  # (norm_db_path, key) -> (turns_tuple, ts)


def _history_kind(key):
    """从 key 解析类型与对象：private-user-123 / group-456-user-789"""
    import re as _re
    m = _re.match(r"^private-user-(\d+)$", key or "")
    if m:
        return "private", m.group(1), None
    m = _re.match(r"^group-(\d+)-user-(\d+)$", key or "")
    if m:
        return "group", m.group(2), m.group(1)
    m = _re.match(r"^group-(\d+)$", key or "")
    if m:
        return "group", None, m.group(1)
    return "other", None, None


def save_histories():
    """把全部对话记忆写入 SQLite（Web 面板据此展示）。

    `updated` 必须是这个会话自己最后一次有过去/来话的时刻，不是这次写盘的时刻。
    """
    import memory_sqlite
    path = _history_store_path()
    dbp = memory_sqlite.db_path_for(path)
    db_key = os.path.normcase(os.path.abspath(dbp))
    mirror = HISTORY_STORE != _DEFAULT_HISTORY_STORE or bool(os.getenv("HISTORIES_MIRROR_JSON"))
    try:
        with memory_sqlite.rw_conn(dbp) as conn:
            _sync_histories_if_needed(conn, path)
            prev_ts = {}
            if mirror or len(histories) > 0:
                for r in conn.execute("SELECT session_key, updated FROM session_histories").fetchall():
                    prev_ts[str(r["session_key"])] = float(r["updated"] or 0.0)
            out = {} if mirror else None
            changed = False
            for key, dq in histories.items():
                turns_tuple = tuple((r, str(c)[:2000]) for r, c in list(dq))
                ts = 0.0
                try:
                    import history_log as _hl
                    ts = _hl.last_ts(key)
                except Exception:
                    ts = 0.0
                ts = ts or float(_history_last_ts.get(key) or 0)
                if not ts:
                    ts = float(prev_ts.get(key) or 0)
                sig = (turns_tuple, ts)
                kind, uid, gid = _history_kind(key)
                if mirror:
                    turns_list = [{"role": r, "content": c} for r, c in turns_tuple]
                    out[key] = {
                        "kind": kind,
                        "user_id": uid,
                        "group_id": gid,
                        "turns": turns_list,
                        "updated": ts,
                    }
                if _SAVED_HIST_SIG.get((db_key, key)) != sig:
                    turns_json = json.dumps(
                        [{"role": r, "content": c} for r, c in turns_tuple],
                        ensure_ascii=False,
                    )
                    conn.execute(
                        "INSERT INTO session_histories("
                        "session_key, kind, user_id, group_id, turns_json, updated, updated_source"
                        ") VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(session_key) DO UPDATE SET "
                        "kind=excluded.kind, user_id=excluded.user_id, group_id=excluded.group_id,"
                        " turns_json=excluded.turns_json, updated=excluded.updated",
                        (str(key), kind, uid, gid, turns_json, float(ts), "log" if ts else ""),
                    )
                    _SAVED_HIST_SIG[(db_key, key)] = sig
                    changed = True
            if changed:
                conn.commit()
            if mirror:
                folder = os.path.dirname(path)
                if folder:
                    os.makedirs(folder, exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(out, f, ensure_ascii=False)
                os.replace(tmp, path)
                memory_sqlite.record_legacy_sync(conn, "histories", path)
                conn.commit()
    except Exception as e:
        print("[记忆落盘失败] " + str(e)[:120], flush=True)


def load_histories():
    """启动时恢复对话记忆（重启不丢上下文）。"""
    import memory_sqlite
    path = _history_store_path()
    try:
        with memory_sqlite.rw_conn(memory_sqlite.db_path_for(path)) as conn:
            _sync_histories_if_needed(conn, path)
            rows = conn.execute("SELECT session_key, turns_json, updated FROM session_histories").fetchall()
        for r in rows:
            key = str(r["session_key"])
            turns = memory_sqlite._jloads(r["turns_json"], [])
            if not turns:
                continue
            dq = histories[key]
            dq.clear()
            for t in turns[-qq_settings.MAX_HISTORY:]:
                dq.append((t.get("role", "user"), t.get("content", "")))
            _history_last_ts[key] = float(r["updated"] or 0)
        if rows:
            print("[对话记忆] 已恢复 %d 个会话" % len(histories), flush=True)
    except Exception as e:
        print("[记忆恢复失败] " + str(e)[:120], flush=True)

# 私聊最近图片缓存：用于用户先发图、后发“看图/这图是什么”时自动补图
private_image_cache = defaultdict(lambda: deque(maxlen=10))
group_message_cache = defaultdict(lambda: deque(maxlen=qq_settings.GROUP_CACHE_MAX_MESSAGES))
# 群聊最近图片缓存：用于群友先发图、后 @ 机器人问“这图是什么”时补图
group_image_cache = defaultdict(lambda: deque(maxlen=50))

group_message_seq = defaultdict(int)
group_last_periodic_seq = defaultdict(int)
periodic_answer_fingerprints = defaultdict(lambda: deque(maxlen=50))
group_memory_summary = defaultdict(str)
group_memory_last_seq = defaultdict(int)
group_memory_last_update_ts = defaultdict(float)
running_tasks = set()
send_lock = asyncio.Lock()



@ceylan_runtime.state_io
def save_periodic_state():
    try:
        state = {
            "group_message_cache": {
                gid: list(dq)
                for gid, dq in group_message_cache.items()
            },
            "group_message_seq": {
                gid: int(seq)
                for gid, seq in group_message_seq.items()
            },
            "group_last_periodic_seq": {
                gid: int(seq)
                for gid, seq in group_last_periodic_seq.items()
            },
            "periodic_answer_fingerprints": {
                gid: list(dq)
                for gid, dq in periodic_answer_fingerprints.items()
            },
        }

        tmp = qq_settings.PERIODIC_STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(qq_settings.PERIODIC_STATE_FILE)

    except Exception as e:
        print(f"[巡群状态保存失败] {e}", flush=True)


@ceylan_runtime.state_io
def load_periodic_state():
    global group_message_cache
    global group_message_seq
    global group_last_periodic_seq
    global periodic_answer_fingerprints

    if not qq_settings.PERIODIC_STATE_FILE.exists():
        return

    try:
        state = json.loads(qq_settings.PERIODIC_STATE_FILE.read_text(encoding="utf-8"))

        group_message_cache = defaultdict(
            lambda: deque(maxlen=qq_settings.GROUP_CACHE_MAX_MESSAGES)
        )

        for gid, items in state.get("group_message_cache", {}).items():
            group_message_cache[str(gid)] = deque(
                items[-qq_settings.GROUP_CACHE_MAX_MESSAGES:],
                maxlen=qq_settings.GROUP_CACHE_MAX_MESSAGES
            )

        group_message_seq = defaultdict(int)
        for gid, seq in state.get("group_message_seq", {}).items():
            group_message_seq[str(gid)] = int(seq)

        group_last_periodic_seq = defaultdict(int)
        for gid, seq in state.get("group_last_periodic_seq", {}).items():
            group_last_periodic_seq[str(gid)] = int(seq)

        periodic_answer_fingerprints = defaultdict(lambda: deque(maxlen=50))
        for gid, items in state.get("periodic_answer_fingerprints", {}).items():
            periodic_answer_fingerprints[str(gid)] = deque(items[-50:], maxlen=50)

        print(
            f"[巡群状态已加载] groups={len(group_message_cache)}",
            flush=True
        )

    except Exception as e:
        print(f"[巡群状态加载失败] {e}", flush=True)


def mark_group_periodic_done(group_id, max_seq):
    group_last_periodic_seq[str(group_id)] = int(max_seq)
    save_periodic_state()


@ceylan_runtime.state_io
def save_group_memory_state():
    try:
        state = {
            "group_memory_summary": dict(group_memory_summary),
            "group_memory_last_seq": {
                gid: int(seq)
                for gid, seq in group_memory_last_seq.items()
            },
            "group_memory_last_update_ts": {
                gid: float(ts)
                for gid, ts in group_memory_last_update_ts.items()
            },
        }

        from safe_store import atomic_write_json
        return atomic_write_json(qq_settings.GROUP_MEMORY_STATE_FILE, state)

    except Exception as e:
        print(f"[群长期记忆保存失败] {e}", flush=True)
        return False


@ceylan_runtime.state_io
def load_group_memory_state():
    global group_memory_summary
    global group_memory_last_seq
    global group_memory_last_update_ts

    if not qq_settings.GROUP_MEMORY_STATE_FILE.exists():
        return

    try:
        state = json.loads(qq_settings.GROUP_MEMORY_STATE_FILE.read_text(encoding="utf-8"))

        group_memory_summary = defaultdict(str)
        for gid, text in state.get("group_memory_summary", {}).items():
            group_memory_summary[str(gid)] = str(text)

        group_memory_last_seq = defaultdict(int)
        for gid, seq in state.get("group_memory_last_seq", {}).items():
            group_memory_last_seq[str(gid)] = int(seq)

        group_memory_last_update_ts = defaultdict(float)
        for gid, ts in state.get("group_memory_last_update_ts", {}).items():
            group_memory_last_update_ts[str(gid)] = float(ts)

        print(
            f"[群长期记忆已加载] groups={len(group_memory_summary)}",
            flush=True
        )

    except Exception as e:
        print(f"[群长期记忆加载失败] {e}", flush=True)


def format_messages_for_memory(group_id, since_seq=0, limit=140, *, from_start=False):
    group_id = str(group_id)
    msgs = list(group_message_cache.get(group_id, []))

    if since_seq:
        msgs = [m for m in msgs if int(m.get("seq", 0)) > int(since_seq)]

    # An advancing cursor must consume the earliest pending window first.
    msgs = msgs[:limit] if from_start else msgs[-limit:]

    lines = []
    max_seq = int(since_seq or 0)

    for m in msgs:
        seq = int(m.get("seq", 0))
        max_seq = max(max_seq, seq)

        is_bot = bool(m.get("is_bot", False))
        if is_bot:
            # 【关键】用「你」而不是「清漪」。
            # 机器人的昵称/显示名/人设名可能不同，叫法一多，看到"清漪: ..."
            # 就不认那是自己说的，转头还否认一遍（"啧，漏嘴了"）。
            name = BOT_SELF_NAME + "（你）"
        else:
            try:
                import member_memory as _mmL2
                name = _mmL2.label(group_id, m.get("user_id"), m.get("nickname")) or "群友"
            except Exception:
                name = m.get("nickname") or m.get("user_id") or "群友"
        text = re.sub(r"\s+", " ", str(m.get("text") or "")).strip()
        name = re.sub(r"\s+", " ", str(name)).strip()
        ts = re.sub(r"\s+", " ", str(m.get("time") or "")).strip()

        img_count = len(list(m.get("image_urls") or []))
        img_note = f" [图片数={img_count}]" if img_count else ""

        if text:
            lines.append(f"seq={seq} [{ts}] {name}: {text}{img_note}")

    return "\n".join(lines), max_seq, len(msgs)


# 分层预算：水群拼 900 字（响应最快档），「认真答」才放宽到 1600。
# 多 700 字 ≈ 1000 token prefill，qwen-flash 增量 <0.15s，2 秒红线守得住；
# 但水群没必要为用不上的记忆付这 0.15 秒。
GROUP_MEMORY_CONTEXT_DEEP_CHARS = int(os.getenv(
    "GROUP_MEMORY_CONTEXT_DEEP_CHARS", "1600"))
