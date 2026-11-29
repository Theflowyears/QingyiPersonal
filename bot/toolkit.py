"""工具路由、执行证据和控制台调用记录。

占卜和表格在本机执行。视频使用专用模型，旧智能体由管理员显式启用。
"""
import hashlib
import json
import logging
import os
import re
import time

from safe_store import atomic_write_json, file_transaction, preserve_corrupt

TOOL_LOG_FILE = None
LOG_MAX = 120

# Agent-only compatibility tools require an explicit deployment opt-in.
TOOLS = {
    "tarot": {"name": "塔罗占卜", "kind": "local", "desc": "本地抽牌并给出牌阵",
              "patterns": r"塔罗|抽牌|牌阵|牌面|^/tarot\b"},
    "zhouyi": {"name": "周易起卦", "kind": "local", "desc": "本地三钱法、动爻与变卦",
               "patterns": r"周易|易经|起.{0,2}卦|卦象|算.{0,2}卦|六爻|六十四卦"},
    "fortune": {"name": "今日运势", "kind": "local", "desc": "四维参考，随抽取结果给出建议",
                "patterns": r"运势|今天运气|今日运|运气怎么样|算算运"
                            r"|(算|卜|占|看)[^。！？]{0,10}(抽卡|单抽|十连|出货|运气|运势)"
                            r"|(抽卡|单抽|十连)[^。！？]{0,8}(能不能|会不会|出不出|可以出)"},
    "video": {"name": "视频分析", "kind": "direct", "desc": "通过专用视频模型读取原始视频附件",
              "patterns": r"这个视频|这段视频|视频里|帮我看看视频|分析一下视频", "needs": "video_url"},
    "video2": {"name": "视频分析·智能体备用", "kind": "agent", "skill": "video-ai-analyzer",
               "timeout": 120, "desc": "管理员开启后可用", "patterns": r"__never_auto__",
               "prompt": "分析视频画面、过程和细节。拿不到视频就如实说明。视频地址：%s"},
    "excel": {"name": "表格统计", "kind": "local_file", "desc": "在服务端读取 CSV / XLSX 并计算数值统计",
              "patterns": r"excel|表格|xlsx|csv|统计一下这表", "needs": "file_url"},
}


def agent_fallback_enabled():
    return os.getenv("TOOL_AGENT_FALLBACK", "").strip().lower() in ("1", "true", "yes", "on")


# 本地工具（不走云端）
LOCAL_TOOLS = {
    "weather": {"name": "天气查询", "kind": "local", "desc": "查真实天气", "patterns": r"天气|气温|下雨|带伞|几度"},
    "search": {"name": "联网搜索", "kind": "local", "desc": "查最新信息", "patterns": r"查|搜|最新|是谁|多少"},
    "memory": {"name": "记忆检索", "kind": "local", "desc": "查群里的长期记忆", "patterns": r"总结|之前说|记得"},
}


def all_tools():
    """给面板用的完整列表。"""
    out = []
    for k, v in TOOLS.items():
        out.append({"key": k, "scope": {"agent": "cloud", "direct": "direct"}.get(v["kind"], "local"),
                    "testable": v["kind"] != "agent" or agent_fallback_enabled(),
                    **{x: v.get(x) for x in ("name", "skill", "desc", "kind")}})
    for k, v in LOCAL_TOOLS.items():
        out.append({"key": k, "scope": "local", "skill": "", **v})
    return out


def pick_agent_tool(text):
    """识别具体工具，由调用方检查这一轮是否要求执行。"""
    from tool_intent import request_text
    t = request_text(text)
    # 塔罗要优先于泛化的「算」
    if re.search(TOOLS["tarot"]["patterns"], t):
        return "tarot"
    if re.search(TOOLS["zhouyi"]["patterns"], t):
        return "zhouyi"
    if re.search(TOOLS["video"]["patterns"], t):
        return "video"
    if re.search(TOOLS["excel"]["patterns"], t, re.I):
        return "excel"
    if re.search(TOOLS["fortune"]["patterns"], t):
        return "fortune"
    return ""


# ── 调用日志 ────────────────────────────────────────────
def _log_path():
    return os.fspath(TOOL_LOG_FILE) if TOOL_LOG_FILE else os.path.join(os.getenv("DATA_DIR", "./data"), "tool_calls.json")


def _load_log(path, *, preserve=False):
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
        raise ValueError("invalid tool log shape")
    except FileNotFoundError:
        return []
    except (UnicodeError, ValueError):
        if preserve and not preserve_corrupt(path):
            return None
        return []
    except OSError as exc:
        logging.getLogger(__name__).warning("tool log read failed: %s", type(exc).__name__)
        return None


def log_call(tool, ok, seconds=0, query="", preview="", error="", extra=None):
    row = {
        "ts": time.time(),
        "time": time.strftime("%m-%d %H:%M:%S"),
        "tool": str(tool),
        "ok": bool(ok),
        "seconds": round(float(seconds or 0), 1),
        "query": str(query)[:80],
        "preview": str(preview)[:160],
        "error": str(error)[:100],
        "extra": extra or {},
    }
    path = _log_path()
    try:
        with file_transaction(path):
            rows = _load_log(path, preserve=True)
            if rows is not None:
                rows.append(row)
                atomic_write_json(path, rows[-LOG_MAX:])
    except OSError as exc:
        logging.getLogger(__name__).warning("tool log transaction failed: %s", type(exc).__name__)


def recent_calls(limit=30):
    limit = int(limit)
    return (_load_log(_log_path()) or [])[-limit:][::-1] if limit > 0 else []


def stats():
    rows = _load_log(_log_path()) or []
    outcomes = dict(success=0, failure=0, unknown=0)
    per = {}
    for row in rows:
        kind = (row.get('extra') or {}).get('outcome')
        if kind not in outcomes:
            kind = 'unknown'
        outcomes[kind] += 1
        item = per.setdefault(row.get('tool'), dict(n=0, ok=0, failure=0, unknown=0))
        item['n'] += 1
        item['ok' if kind == 'success' else kind] += 1
    return dict(total=len(rows), ok=outcomes['success'], fail=outcomes['failure'],
                unknown=outcomes['unknown'], outcomes=outcomes, by_tool=per,
                avg_seconds=round(sum(float(r.get('seconds') or 0) for r in rows) / len(rows), 1) if rows else 0)


# ── 执行 ────────────────────────────────────────────────
def _local_artifact(path):
    """URL / 模型声称的路径不是落盘证据；只承认实际存在的非空文件。"""
    try:
        return isinstance(path, (str, os.PathLike)) and os.path.isfile(path) and os.path.getsize(path) > 0
    except (OSError, ValueError, TypeError):
        return False


def _tool_outcome(result, evidence):
    """不同 I/O 的完成证据不同，绝不拿 Agent 的 legacy ok+text 代替完成。"""
    if not isinstance(result, dict):
        return "failure" if evidence == "agent" else "unknown"
    if result.get("ok") is False:
        return "failure"
    if evidence == "agent":
        declared = result.get("outcome")
        if declared in ("success", "failure", "unknown"):
            return declared
        artifacts = [result.get("path")]
        for key in ("images", "audio"):
            values = result.get(key)
            if isinstance(values, (list, tuple)):
                artifacts.extend(values)
        if any(_local_artifact(path) for path in artifacts):
            return "success"
        if not (str(result.get("text") or "").strip() or result.get("images") or result.get("audio") or result.get("path")):
            return "failure"
        return "unknown"
    if result.get("ok") is not True:
        return "unknown"
    if evidence == "artifact":
        return "success" if _local_artifact(result.get("path")) else "unknown"
    if evidence == "text":
        text = result.get("text")
        return "success" if isinstance(text, str) and text.strip() else "unknown"
    return "unknown"


def _record_tool_execution(tool, ref, result, *, evidence, session="", visibility="private",
                           run_id=None, evidence_origin=None, reason=""):
    """公共 I/O 收口复用；ref 只存摘要，reason 只能是调用点给的固定分类。"""
    outcome = _tool_outcome(result, evidence)
    if not reason:
        reason = {"success": "completion_evidence", "failure": "execution_failed",
                  "unknown": "completion_unverified"}[outcome]
    if outcome != "success":
        logging.getLogger(__name__).warning("tool_result tool=%s outcome=%s boundary=%s", tool, outcome, reason)
    digest = "sha256:" + hashlib.sha256(str(ref or "").encode("utf-8")).hexdigest()
    try:
        import self_model
        eid = self_model.record_tool_result(
            tool, digest, outcome=outcome, session=session, visibility=visibility,
            run_id=run_id, evidence_origin=evidence_origin, reason=reason)
        if not eid:
            logging.getLogger(__name__).error("tool_result write failed tool=%s", tool)
    except Exception:
        # 记账坏了不能吞掉真实 I/O 结果，也不能静默丢失证据。
        logging.getLogger(__name__).exception("tool_result write failed tool=%s", tool)
    return outcome


async def run_agent_tool(key, question, context="", *, session="", visibility="private",
                         run_id=None, evidence_origin=None):
    """legacy ok 表示可消费输出；outcome 才表示有无任务完成证据。"""
    import uuid
    execution = run_id or uuid.uuid4().hex
    t0 = time.time()
    result = {"ok": False, "error": "执行未完成"}
    reason = ""
    try:
        cfg = TOOLS.get(key)
        if not cfg:
            result = {"ok": False, "error": "没有这个工具: " + str(key)}
            reason = "unknown_tool"
        elif cfg.get("kind") == "local":
            # 占卜类本地真随机，一次给完，不走云端（云端装技能常失败/留半截）。
            import local_divination
            raw = local_divination.run_local(key, question)
            text = str(raw.get("text") or "").strip()
            ok = bool(raw.get("ok") and text)
            result = {"ok": ok, "text": text, "seconds": round(time.time() - t0, 1),
                      "error": "" if ok else str(raw.get("error") or "没有产出"),
                      "images": [], "audio": []}
            outcome = _tool_outcome(result, "text")
            result["outcome"] = outcome
        elif cfg["kind"] in ("direct", "local_file"):
            import local_attachments
            address = str(question or "").strip().rsplit("文件地址：", 1)[-1].strip()
            if cfg["kind"] == "direct":
                result = await local_attachments.video(address)
            else:
                result = await local_attachments.table(address)
        elif not agent_fallback_enabled():
            result = {"ok": False, "error": "智能体备用通道未启用"}
            reason = "agent_disabled"
        else:
            import qwen_agent as qa
            if not qa.configured():
                result = {"ok": False, "error": "Agent 未配置"}
                reason = "not_configured"
            else:
                subj = str(question or "").strip()
                if context:
                    subj += "\n\n补充背景：" + str(context)[:300]
                raw = await qa.run(cfg["prompt"] % subj, timeout=cfg.get("timeout") or 150,
                                   title="tool:" + key)
                outcome = _tool_outcome(raw, "agent")
                if not isinstance(raw, dict):
                    raw = {}
                text = str(raw.get("text") or "").strip()
                ok = bool(raw.get("ok") and text)  # 保持旧调用语义，不能当任务成功使用
                result = {
                    "ok": ok, "text": text, "seconds": round(time.time() - t0, 1),
                    "error": "" if ok else str(raw.get("error") or "没有产出"),
                    "images": raw.get("images") or [], "audio": raw.get("audio") or [],
                    "outcome": outcome,
                }
    except Exception as exc:
        reason = "exception:" + type(exc).__name__
        result = {"ok": False, "error": type(exc).__name__}
    finally:
        # 取消同样留失败证据，再由 asyncio 正常传播取消；不在下层重复包同一执行。
        ev = "agent" if (TOOLS.get(key) or {}).get("kind") == "agent" else "text"
        if ev == "text":
            observed = result  # 本地要保留 ok/text，归约成 outcome 会丢完成证据
        elif "outcome" in result:
            observed = {"outcome": result["outcome"]}
        else:
            observed = result
        outcome = _record_tool_execution(
            key, question, observed, evidence=ev, session=session, visibility=visibility,
            run_id=execution, evidence_origin=evidence_origin, reason=reason)
        result["outcome"] = outcome
        result["run_id"] = execution
        try:
            log_call(key, result.get("ok"), time.time() - t0, key if key in ("video", "video2", "excel") else question,
                     preview=result.get("text", "")[:150], error=result.get("error", ""),
                     extra={"outcome": outcome, "run_id": execution, "session": session})
        except Exception:
            logging.getLogger(__name__).exception("tool call log failed tool=%s", key)
    return result


def build_block(key, result, question=""):
    """把工具结果包成给她看的提示词。"""
    cfg = TOOLS.get(key) or {}
    name = cfg.get("name") or key
    if result.get("outcome") == "unknown":
        return (
            "\n\n【「%s」返回了内容，但任务是否完成尚未核验】\n%s\n"
            "这些只是工具返回的叙述，不是完成证据；不要声称已办完或已真实抽取。\n"
            % (name, str(result.get("text") or "")[:2000])
        )
    if result.get("outcome") == "failure" or not result.get("ok"):
        return (
            "\n\n【你刚想用「%s」，但没成功】\n原因：%s\n"
            "别编结果。如实说一句「这个我没弄成」，或者换个办法。\n"
            % (name, str(result.get("error") or "未知")[:60])
        )
    body = str(result.get("text") or "").strip()
    return (
        "\n\n【你刚用「%s」办完了 · 以下是真实结果，照它说，不许改数字和牌名】\n%s\n\n"
        "用你自己的口气把结论转述给他：先说结果，再说对他的意义，"
        "可以带你的态度（比如吐槽他运气），但事实部分必须照上面的来。\n"
        % (name, body[:2000])
    )
