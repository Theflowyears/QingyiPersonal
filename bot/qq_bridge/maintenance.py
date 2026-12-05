"""Group lifecycle cleanup and periodic interest research."""

import os
from project_config import BOT_SELF_NAME
from . import autonomy as qq_autonomy
from . import generation as qq_generation
from . import group_activity as qq_group_activity
from . import history as qq_history
from . import transport as qq_transport


async def fetch_group_list(ws, timeout=20):
    """取账号当前所在群列表。取不到返回 None（不要当成"群全没了"）。"""
    if getattr(ws, "native_text_only", False) is True:
        return None
    reply = None
    # 优先用 napcat_channel 的请求-响应通道（已有 echo 匹配）
    try:
        import napcat_channel
        ch = getattr(napcat_channel, "channel", None)
        if ch is not None and not ch.is_supported("get_group_list"):
            return None
        if ch is not None and getattr(ch, "ws", None) is not None:
            reply = await ch.call("get_group_list", {}, timeout=timeout)
            if not ch.is_supported("get_group_list"):
                return None
    except Exception as e:
        print("[群清理] channel 调用失败 " + type(e).__name__, flush=True)
    if reply is None:
        reply = await qq_transport.onebot_call(ws, "get_group_list", {}, timeout=timeout)
    if not isinstance(reply, dict):
        return None
    if reply.get("status") not in ("ok", "async") and int(reply.get("retcode", 0) or 0) != 0:
        return None
    data = reply.get("data")
    if not isinstance(data, list):
        return None
    out = []
    for g in data:
        if isinstance(g, dict) and g.get("group_id") is not None:
            out.append(str(g["group_id"]))
    return out


def purge_group_data(gid):
    """把某个群在本地的所有痕迹删掉，返回删了哪些项。"""
    gid = str(gid)
    removed = []

    def _drop(d, name):
        try:
            if gid in d:
                d.pop(gid, None)
                removed.append(name)
        except Exception:
            pass

    for name in ("group_message_cache", "group_memory_summary", "group_memory_last_seq",
                 "group_memory_last_update_ts", "group_last_periodic_seq",
                 "group_image_cache", "group_message_seq"):
        _drop(getattr(qq_history, name), name)
    _drop(qq_group_activity._auto_reply_state, "_auto_reply_state")

    # 群级对话历史
    try:
        gone = [k for k in list(qq_history.histories) if k.startswith("group-" + gid + "-")]
        for k in gone:
            qq_history.histories.pop(k, None)
        if gone:
            removed.append("histories(%d)" % len(gone))
    except Exception:
        pass

    # 群级长期记忆（键形如 group-<gid> 和 group-<gid>-<uid>）
    try:
        gone2 = [k for k in list(qq_history.private_memory_summary)
                 if k == "group-" + gid or k.startswith("group-" + gid + "-")]
        for k in gone2:
            qq_history.private_memory_summary.pop(k, None)
        if gone2:
            removed.append("private_memory(%d)" % len(gone2))
    except Exception:
        pass

    # 群成员档案
    try:
        import member_memory
        mm = member_memory._load()
        if gid in mm:
            mm.pop(gid, None)
            member_memory._save(mm)
            removed.append("member_memory")
    except Exception:
        pass

    # 群事实库
    try:
        import group_memory_store as _gms
        data = _gms._load(force=True)
        if gid in (data.get("groups") or {}):
            data["groups"].pop(gid, None)
            _gms._save(data)
            removed.append("group_facts")
    except Exception:
        pass

    # 统计与事件日志里可能也留着这个群
    try:
        import sys as _sys
        _fr = _sys.modules.get("ceylan_fun_runtime")
        if _fr is not None:
            _st = getattr(_fr, "STATE", None) or {}
            if str(gid) in (_st.get("groups") or {}):
                _st["groups"].pop(str(gid), None)
                try:
                    _fr.save()
                except Exception:
                    pass
                removed.append("fun-stats")
    except Exception:
        pass
    try:
        if str(gid) in qq_history.periodic_answer_fingerprints:
            qq_history.periodic_answer_fingerprints.pop(str(gid), None)
            removed.append("periodic-fingerprints")
    except Exception:
        pass
    try:
        import sys as _sys2
        _ob = _sys2.modules.get("ceylan_observer")
        _ev = getattr(_ob, "EVENTS", None)
        if isinstance(_ev, list):
            _kept = [e for e in _ev if str((e or {}).get("group")) != str(gid)]
            if len(_kept) != len(_ev):
                _ev[:] = _kept
                removed.append("observer-events")
    except Exception:
        pass

    if removed:
        try:
            qq_history.save_histories()
        except Exception:
            pass
        # 只在内存里确实有数据时才回写，避免在不完整进程里把别的群写空
        try:
            if len(qq_history.group_memory_summary) > 0:
                qq_history.save_group_memory_state()
        except Exception:
            pass
        print("[群清理] %s 已不存在，删除本地数据: %s" % (gid, ", ".join(removed)), flush=True)
    return removed


async def purge_dead_groups(ws):
    """对比账号真实群列表，把已经没了的群清掉。"""
    ids = await fetch_group_list(ws)
    if not ids:
        return []          # 拿不到列表就什么都不动，避免误删
    alive = set(ids)
    known = set()
    try:
        known |= set(qq_history.group_message_cache.keys())
    except Exception:
        pass
    try:
        known |= set(qq_history.group_memory_summary.keys())
    except Exception:
        pass
    dead = sorted(known - alive)
    if not dead:
        return []
    done = []
    for gid in dead:
        if purge_group_data(gid):
            done.append(gid)
    return done


# ===== 兴趣机制：聊到她在意的东西，自己去查、自己记 =====
INTEREST_ENABLED = os.getenv("INTEREST_ENABLED", "1").strip() == "1"
INTEREST_INTERVAL_SECONDS = int(os.getenv("INTEREST_INTERVAL_SECONDS", "1800"))
INTEREST_MIN_MESSAGES = int(os.getenv("INTEREST_MIN_MESSAGES", "6"))
INTEREST_MAX_PER_DAY = int(os.getenv("INTEREST_MAX_PER_DAY", "0"))   # 0 = 不限次数
_INTEREST_STATE = {"day": "", "count": 0, "last_ts": 0.0}


def _interest_quota_ok():
    """每天查几次。设成 0 表示不限——她想知道什么就去查。"""
    import datetime
    today = datetime.date.today().isoformat()
    st = _INTEREST_STATE
    if st["day"] != today:
        st["day"] = today
        st["count"] = 0
    if INTEREST_MAX_PER_DAY <= 0:
        return True
    return st["count"] < INTEREST_MAX_PER_DAY


async def explore_group_interest(group_id):
    """看一段群聊，判断她是否感兴趣；感兴趣就自己搜、自己记。"""
    import json as _json
    import time as _time

    if not _interest_quota_ok():
        return False

    gid = str(group_id)
    msgs = list(qq_history.group_message_cache.get(gid, []))[-30:]
    if len(msgs) < INTEREST_MIN_MESSAGES:
        return False

    now = _time.time()
    # m["time"] 是 "11:34:20" 这种给人看的字符串，float() 会直接炸。
    # 正经时间戳在 ts_epoch 里（有就取，没有就当刚发生）。
    def _age(m):
        try:
            return now - float(m.get("ts_epoch") or now)
        except Exception:
            return 0.0
    recent = [m for m in msgs if _age(m) < 1800]
    if len(recent) < INTEREST_MIN_MESSAGES:
        return False

    lines = []
    for m in recent[-30:]:
        who = m.get("nickname") or m.get("user_id") or "某人"
        txt = str(m.get("text") or "").strip()
        if txt:
            lines.append("%s：%s" % (who, txt[:120]))
    if not lines:
        return False

    transcript = "\n".join(lines)

    # 先看她自己怎么想：有没有勾起好奇
    probe = (
        "下面是 QQ 群里大家最近聊的内容。你是群里的示例角色「%s」。\n"
        "请问：这里面有没有让你真心好奇、想自己去查一查的东西？\n"
        "标准：要具体、可查、跟聊天内容相关（比如游戏设定、作品角色、某个新闻、某个东西的来历）。\n"
        "如果只是闲聊、情绪、表情包、没有可查的点，就算不感兴趣。\n\n"
        "【最近聊天】\n%s\n\n"
        "只输出 JSON：\n"
        '{"interested": true 或 false, "topic": "想查的具体话题，一句话", "why": "为什么想查，20字内"}'
    ) % (BOT_SELF_NAME, transcript)

    try:
        raw = await qq_generation.call_openclaw(
            [{"role": "user", "content": probe}],
            max_tokens=200, timeout=90, chat_fast=True,
        )
    except Exception as e:
        print("[兴趣] 判断失败 " + type(e).__name__, flush=True)
        return False

    txt = str(raw or "").strip()
    a = txt.find("{")
    b = txt.rfind("}")
    if a < 0 or b <= a:
        return False
    try:
        got = _json.loads(txt[a:b + 1])
    except Exception:
        return False
    if not isinstance(got, dict) or not got.get("interested"):
        return False

    topic = str(got.get("topic") or "").strip()[:60]
    if len(topic) < 2:
        return False

    import knowledge_base as _kb
    if _kb.get(topic):
        print("[兴趣] 「%s」已经查过了，跳过" % topic, flush=True)
        return False

    # 搜 + 相关性门 + 她判定入库，全走好奇度那一条链路。
    # 以前这里自己又写了一遍「搜到就按长度记」，于是同一件事有两套门禁：
    # 群里补话那套过相关性门，私下这套不过 —— 字典页就是这么混进知识库的。
    found, keys = await qq_autonomy._curiosity_lookup(topic)
    _INTEREST_STATE["count"] += 1
    _INTEREST_STATE["last_ts"] = _time.time()
    qq_autonomy._curiosity_learn(topic, found, keys)
    if not found:
        print("[兴趣] 「%s」没查到对得上的东西" % topic, flush=True)
        return False

    # 也算一段她的经历
    try:
        import persona_growth
        persona_growth.record_experience(
            "自己好奇去查了「%s」：%s" % (topic, str(got.get("why") or "")[:40]))
    except Exception:
        pass

    print("[兴趣] 群里聊到「%s」，自己去查了并记进知识库（今日第 %d 次）"
          % (topic, _INTEREST_STATE["count"]), flush=True)
    return True


async def interest_worker():
    """每半小时看一眼群聊，感兴趣就自己去查。"""
    import asyncio
    await asyncio.sleep(240)
    while True:
        try:
            if INTEREST_ENABLED:
                for gid in list(qq_history.group_message_cache.keys()):
                    try:
                        await explore_group_interest(gid)
                    except Exception as e:
                        print("[兴趣] 群 %s 异常 %s: %s" % (gid, type(e).__name__, str(e)[:120]), flush=True)
                        import traceback as _itb
                        _itb.print_exc()
        except Exception as e:
            print("[兴趣] 循环异常 " + type(e).__name__, flush=True)
        await asyncio.sleep(INTEREST_INTERVAL_SECONDS)


async def periodic_group_liveness():
    """每 10 分钟核对一次群列表。"""
    import asyncio
    await asyncio.sleep(60)
    _ws = qq_transport._BRIDGE_WS.get("ws")
    while True:
        try:
            if _ws is not None:
                _ids = await fetch_group_list(_ws)
                if _ids is None:
                    print("[群清理] 取不到群列表，本轮跳过", flush=True)
                else:
                    _known = set(qq_history.group_message_cache) | set(qq_history.group_memory_summary)
                    _dead = sorted(_known - set(_ids))
                    print("[群清理] 账号在 %d 个群，本地记录 %d 个，失效 %d 个"
                          % (len(_ids), len(_known), len(_dead)), flush=True)
                    for _gid in _dead:
                        purge_group_data(_gid)
        except Exception as e:
            print("[群清理] 巡检异常 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        await asyncio.sleep(600)
