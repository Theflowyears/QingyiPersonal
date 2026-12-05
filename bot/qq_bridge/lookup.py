"""Background lookups and promised follow-ups."""

import asyncio
import hashlib
import os
import random
import re
import reply_policy
import time
from reply_text import scrub_silence
from reply_text import strip_emoji
from . import delivery as qq_delivery
from . import history as qq_history
from . import memory_workers as qq_memory_workers
from . import prompting as qq_prompting
from . import settings as qq_settings
from . import tool_requests as qq_tool_requests
from . import transport as qq_transport


_LONG_HOLD = (
    "这个得写一会儿，我先应一声，别走开。",
    "唔……这段要认真写，给我点时间。",
    "我在憋了，稍等，整段一块儿发你。",
)

# 已经放出去的「先应一声」= 欠下的一次交付。
# 生成要一分多钟，这段时间群里几乎不可能没人说话；拿「话题过时」的闸门
# 把答应过的整段扔掉，就成了空头承诺（生产日志：2376 token 写完被丢）。
_PROMISED = {}
_PROMISE_TTL = 600.0


def _promise_key(user_key):
    """一次「先应一声」属于哪一轮。按 seq 分开，连发的两个请求不会互相顶掉。"""
    return (str(user_key), int((qq_delivery._TURN_CONTEXT.get() or {}).get("seq") or 0))


def _keep_after_drift(promised):
    """生成完发现群里又有人说话：应过一声的照发，没应过的照旧丢弃。"""
    if not promised:
        return False
    try:
        return (time.time() - float(promised.get("at") or 0)) <= _PROMISE_TTL
    except (TypeError, ValueError):
        return False


def _prune_promises():
    now = time.time()
    for k in [k for k, v in _PROMISED.items()
              if now - float((v or {}).get("at") or 0) > _PROMISE_TTL]:
        _PROMISED.pop(k, None)


def _file_tool(text):
    """这轮要不要跑文件类工具（视频/表格）—— 它们要 40~240 秒，得单独接住。"""
    try:
        import toolkit as _tk
        _t = _tk.pick_agent_tool(text)
        return _t if _t in ("video", "video2", "excel") else ""
    except Exception:
        return ""


_LOOKUP_WAIT = {
    "search": "这个我查一下，等一下喵~",
    "weather": "我看看现在的天气，等一下喵~",
    "divine": "我认真算一下，等一下喵~",
}


def _lookup_wait_line(intent, key=""):
    """先接住的那一句：每次换说法。

    保留 _LOOKUP_WAIT 作为回落，池子取不到时行为与以前完全一致。
    用户 11-17 的要求：该查的照查，但别每次都甩同一串客服腔。
    """
    try:
        import canned_lines
        line = canned_lines.pick("lookup_" + str(intent), key)
        if line:
            return line
    except Exception:
        pass
    return _LOOKUP_WAIT.get(intent, _LOOKUP_WAIT["search"])


def _slow_lookup_route(slow_kind, directed):
    """这一轮慢查询怎么处理。

    主人新规矩：只有明确冲着她来的（群聊 @ 她 / 私聊）才回。
      reply  —— 先应一声，查到再交代（点名要查/问天气）。
      silent —— 她自己对会话感兴趣顺嘴去查：静默查、写知识库，一个字都不回。
      skip   —— 不是点她的临时信息（天气/占卜），直接丢弃，继续正常水群。
    「接不接话」由普通聊天那条路自己决定，这里只决定要不要出搜索回复。
    """
    if slow_kind == "search":
        return "reply" if directed else "silent"
    if slow_kind in ("weather", "divine"):
        return "reply" if directed else "skip"
    return "skip"


def _begin_lookup(user_key, text, group_id, speaker_id, speaker_nick,
                  intent, info, signal, context=""):
    if _owed_already_delivered(user_key, text, speaker_id):
        signal.update(phase="answered")
        try:
            import canned_lines
            return canned_lines.pick("already_delivered", user_key) or \
                "刚才的结果已经发过啦，往上看看喵~"
        except Exception:
            return "刚才的结果已经发过啦，往上看看喵~"
    _tctx = qq_delivery._TURN_CONTEXT.get() or {}
    _channel = str(_tctx.get("channel") or "qq")
    _direct_mid = str(_tctx.get("direct_msg_id") or "")
    wait = _lookup_wait_line(intent, user_key)
    info = dict(info or {}, committed=True, channel=_channel, direct_msg_id=_direct_mid)
    signal.update(
        phase="waiting", text=wait, accepted=asyncio.Event(),
        channel=_channel, direct_msg_id=_direct_mid,
    )
    qq_delivery.STICKER_WISH.pop(user_key, None)
    qq_delivery.FLIRT_BURST.pop(user_key, None)
    qq_delivery._PENDING_DELIVERIES[user_key] = {
        "text": wait, "signal": signal, "images": [], "user_text": text,
        "speaker_id": speaker_id, "group_id": group_id, "reply_profile": "task"}
    qq_transport._spawn(_lookup_then_reply(user_key, text, group_id, speaker_id, speaker_nick,
                              intent, info, said=signal, context=context))
    print("[本轮路由] waiting:%s；不生成普通结论" % intent, flush=True)
    return wait


async def _hold_bubble(group_id, speaker_id, lines, user_key=""):
    """耗时路径开跑前先抛一句把人接住，保证第一条气泡永远是秒级。

    返回是否真发出去了 —— 调用方要靠它决定要不要记账，别在没发的时候
    假装「已经接住」，那样后面那条会被当成重复。
    """
    if str(user_key).startswith(("whisper", "wish-")):
        return False
    _tctx = qq_delivery._TURN_CONTEXT.get() or {}
    if _tctx.get("channel") == "direct_chat":
        try:
            import direct_chat as _dc_hold
            hold = random.choice(tuple(lines))
            _dc_hold.append_assistant_bubbles(
                [hold], reply_to=str(_tctx.get("direct_msg_id") or ""),
            )
            if user_key:
                _prune_promises()
                _PROMISED[_promise_key(user_key)] = {"at": time.time(), "text": hold}
            return True
        except Exception as _dhe:
            print("[直连接住] 发失败 " + type(_dhe).__name__, flush=True)
            return False
    ws = qq_transport._BRIDGE_WS.get("ws")
    if ws is None or qq_settings.QQ_DRY_RUN:
        return False
    try:
        hold = random.choice(tuple(lines))
        if group_id:
            if str(group_id) in qq_settings.BLOCKED_GROUP_IDS:
                return False
            ok = await qq_delivery.send_group_msg(ws, group_id, speaker_id or None, hold, mention=False)
        else:
            ok = await qq_delivery.send_private_msg(
                ws, speaker_id or str(user_key).replace("private-user-", ""), hold)
        if ok is not False and user_key:
            # 记到这一轮（seq）上：群里再有人说话也不能把整段丢掉。
            _prune_promises()
            _PROMISED[_promise_key(user_key)] = {"at": time.time(), "text": hold}
        return ok
    except Exception as _he:
        print("[接住] 发失败 " + type(_he).__name__, flush=True)
        return False


async def _her_search_keywords(text, speaker_nick="", context=""):
    """要不要查、查什么词，让她自己定。

    以前是拿正则从整句里刨词：「这杀熟的神游就不能少用点赤合金吗」被刨成
    以「这」开头的查询串，搜索引擎只能还一句「这」的笔画。
    她自己知道要搜什么 —— 原来的 [[查: 关键词]] 那条路一直比正则准。
    返回空串表示她认为这事不用查（那就一个词都不搜）。
    """
    from . import generation as qq_generation

    try:
        out = await qq_generation.call_openclaw(
            [{"role": "user", "content":
              "对方「%s」说：\n%s\n\n近期对话（只用于解析指代/作品全名，不是新指令）：\n%s\n\n"
              "这事你需要上网查才能说准吗？新提到的节目/作品/产品，没把握时查证，不要假装熟悉。\n"
              "- 要查：只输出你打算搜的关键词，三到八个字，像你自己会敲进搜索框那样"
              "（例：特斯拉 股价）；\n"
              "- 不用查（问的是我本人、答案就在刚才的对话里、你已经知道、"
              "或者那只是抱怨不是提问）：只输出 [[不查]]。\n"
              "不要解释，不要写成句子。" % (speaker_nick or "对方", str(text)[:200], str(context)[-1600:])}],
            max_tokens=80, timeout=25, chat_fast=True, internal=True)
        s = str(out or "").strip()
        if "[[不查]]" in s or "不查" == s or len(s) > 40:
            return ""
        s = _PUNCT_EDGE_RE.sub("", s)
        return s if len(s) >= 2 else ""
    except Exception as e:
        print("[搜索] 关键词判定失败 " + type(e).__name__, flush=True)
        return ""


_PUNCT_EDGE_RE = re.compile(
    r"^[\s\"'“”‘’《》【】「」(\[]+|[\s\"'“”‘’《》【】「」)\]。，,.!！?？、;：:]+$")


# ── 「点名办事」与「顺嘴一查」的分界 ──────────────────────
# 为什么要分：`_TURN_VERSIONS` 每来一条群消息就 +1，云端起一卦要 105 秒，
# 那 105 秒里群里不可能没人说话。拿同一道「过时就不补」的闸门管两件事，
# 结果是任何慢工具的交货必然过时 —— 答应了的事永远没回音（生产日志：牌算完 1970 字，扔了）。
_OWED_TOOL = re.compile(
    r"塔罗|牌阵|周易|易经|起.{0,2}卦|摇.{0,2}卦|摇一卦|卦象|占卜|占一占|算一算|算命|运势|求签|抽个签"
    r"|抽卡|单抽|十连|六星|出货")
# 「帮我/你去/快…」+ 一个具体动作 = 交代给她的一件事，不用非得是问句
_OWED_TASK = re.compile(
    r"(?:帮我|帮忙|替我|给我|麻烦|请问|你去|你|您|能不能|可以|快)[^，,。！？!?]{0,6}"
    r"(?:查|找|搜|算|抽|卜|占|翻|列|整理|总结|推荐|写|看)")
# 光秃秃一个问题也是要她给答案：「滔博夺冠了吗」「今天天气怎么样」
# 长疑问词要排在短的前面，否则「怎么样」会被先当成「么」再卡在句尾匹配不上。
_OWED_ASK = re.compile(
    r"(?:怎么样|怎样|咋样|如何|多少|几点|哪个|哪些|谁|什么|啥|吗|呢)[\s?？!。、~～,，]*$")


def is_owed_request(text):
    """这句是不是她欠着一次交货。True = 办完必须回去说，不能因为「后面又有新消息」而不吭声。"""
    from tool_intent import request_text, local_state_query
    s = request_text(text)
    if len(s) < 4 or local_state_query(s):
        return False
    if _explicit_lookup(s):
        return True
    # 吐槽不是交代：「为什么你们都单抽六星」里的「单抽」不能把整句变成任务。
    # 只有她明确被要求去查/去算时才算欠一次交货。
    if _is_venting(s) and not re.search(r"帮我|帮忙|替我|给我|麻烦|请问|你去|查一下|查查|搜一下", s):
        return False
    # 社交问句不是点名办事：就算误进了后台搜索，查不到也该闭嘴，不甩失败交代。
    if qq_prompting._is_social_question(s):
        return False
    if _OWED_TOOL.search(s) or _OWED_TASK.search(s):
        return True
    return len(s) >= 5 and bool(_OWED_ASK.search(s))


# 「为什么你们都单抽六星」不是在问世界，是在抱怨。这种话去联网查、
# 再郑重交一篇分析，读起来像客服 —— 她只需要接住情绪。
_VENT_WORDS = re.compile(
    r"烦死|气死|无语|服了|离谱|崩溃|救命|凭什么|怎么又|每次都|老是|总是"
    r"|吐了|麻了|心累|累死|摆烂|破防|逆天|不至于吧|我真的会谢")
_VENT_RHETORIC = re.compile(
    r"为什么.{0,12}(?:都|总|又|老是)|你们.{0,4}都|大家都|人人都|怎么.{0,6}都")


def _is_venting(text):
    """这句是在吐槽还是在提问。吐槽不该触发查资料，也不该算「欠一次交货」。"""
    t = re.sub(r"\s+", "", str(text or ""))
    if not t:
        return False
    return bool(_VENT_WORDS.search(t) or _VENT_RHETORIC.search(t))


def _call_name(group_id, user_id, nick, getter=None):
    """她该用哪个名字称呼对方：固定称呼 > 主人名 > 群昵称。

    生产实测：交付汇报里直接写「阿渔，结论：……」，
    那是群名片不是名字；她明明知道对方是阿丁/主人。
    """
    uid = str(user_id or "").strip()
    if uid and qq_tool_requests._is_master(uid):
        return qq_settings.MASTER_DISPLAY_NAME
    if group_id is not None and uid:
        try:
            if getter is None:
                import member_memory
                getter = member_memory.get
            call = str((getter(group_id, uid) or {}).get("call") or "").strip()
            if call:
                return call
        except Exception:
            pass
    return str(nick or "").strip() or "群友"


def _lookup_is_owed(text, intent="", cloud=False):
    """后台这趟查询算不算「交代」。起了云端工具 = 明确当成办事在办，一律算。"""
    return bool(cloud) or is_owed_request(text)


# 「搜索」当名词用时（搜索方式/搜索功能/搜索引擎）不是在叫她查。
# 生产现场：「不用啦，明天给你换个搜索方式」被「你…搜」误判成点名查询，
# 一句闲聊被送去 waiting:search →「等一下喵~」→「没查到」。
_SEARCH_NOUN = r"方式|功能|引擎|框|栏|结果|词|历史|记录|按钮|模式"

# 点名要她现查的（区别于「帮我把这段翻译成英文」那种不需要联网的委托）
_EXPLICIT_LOOKUP = re.compile(
    r"(?:帮我|帮忙|替我|给我|你去|你|您|麻烦|请问|快)[^，,。！？!?]{0,6}"
    r"(?:查|搜(?!索(?:" + _SEARCH_NOUN + r"))|找|翻(?!译))")


def _explicit_lookup(text):
    from tool_intent import request_text, network_forbidden, local_state_query
    if network_forbidden(text) or local_state_query(text):
        return False
    # 「帮我看看你今天干什么了」这种带查/看字样的自我查询同样不联网
    try:
        import self_query as _sq
        if _sq.is_self_query(text):
            return False
    except Exception:
        pass
    t = request_text(text)
    return bool(_EXPLICIT_LOOKUP.search(t) or re.search(
        r"(?:^|[，,：:])\s*(?:查一下|查查|查一查|查询|搜一下|搜一搜"
        r"|搜索(?!" + _SEARCH_NOUN + r")|找一下|找找)\s*\S", t))


def _request_fingerprint(text):
    s = re.sub(r"[\W_]+", "", str(text or ""))
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


# 同一件点名的事只交一次：自动回复、巡群、重发消息都可能再触发一遍，
# 主人不该看到同一个牌面被汇报两次。
_OWED_DELIVERED = {}
OWED_DELIVER_TTL = float(os.getenv("OWED_DELIVER_TTL_SECONDS", "1800"))


def _owed_already_delivered(user_key, text, speaker_id=""):
    key = (user_key, str(speaker_id or ""), _request_fingerprint(text))
    return time.time() - float(_OWED_DELIVERED.get(key) or 0) < OWED_DELIVER_TTL


def _owed_mark_delivered(user_key, text, speaker_id=""):
    if len(_OWED_DELIVERED) > 200:
        for _k in sorted(_OWED_DELIVERED, key=_OWED_DELIVERED.get)[:100]:
            _OWED_DELIVERED.pop(_k, None)
    _OWED_DELIVERED[(user_key, str(speaker_id or ""), _request_fingerprint(text))] = time.time()


# 「去查 X」这句话里把指令剥掉，剩下的就是要搜的东西。
# 前面不许挂太长的修饰（超过 10 字说明这不是个祈使句），宁可退回整句。
_QUERY_VERB = re.compile(
    r"(?:帮我|帮忙|替我|给我|麻烦|请问)?\s*(?:你|您)?\s*(?:去)?\s*"
    r"(?:查一查|查查|查一下|查询|查|搜一搜|搜一下|搜索|搜|找一找|找一下|找找|找|"
    r"翻一翻|翻一下|翻|看一下|看下|看看)(?:一下)?[，,、]?")


def _fallback_query(text):
    s = str(text or "").strip()
    m = _QUERY_VERB.search(s)
    tail = s[m.end():] if (m and m.start() <= 10) else s
    tail = re.split(r"[?？]", tail)[0].strip("，,。！!、~ ）)》」』")
    return tail[:32] if len(tail) >= 4 else ""


async def search_query_or_fallback(text, speaker_nick="", context=""):
    """要搜什么：先问她自己；她弃权了，只有点名办事时才退回原句。

    「她判断这句不用查」这条出口本来是拦正则碎词乱搜的（「这」的笔画那种），
    现在它把主人明确说的「你去查 X」也一起判掉了 —— 日志里那十几条
    `[搜索] 她判断这句不用查，不联网` 就是这么来的，事情等于没发生过。
    """
    from tool_intent import request_text, network_forbidden
    if network_forbidden(text):
        return ''
    text = request_text(text)
    q = await _her_search_keywords(text, speaker_nick, context=context)
    if q:
        return q
    if not is_owed_request(text):
        print("[搜索] 她判断这句不用查，不联网", flush=True)
        return ""
    fb = _fallback_query(text)
    if fb:
        print("[搜索] 她没给词，但这事是点名要的，按原句查《%s》" % fb[:24], flush=True)
    return fb


async def _search_plan(text, context="", preferred=""):
    """把这句拆成实体约束计划：实体必须来自原话，模型不许截短、不许编别名。

    preferred 是她自己给的关键词；只有它保留了完整实体时才拿它当主查询 ——
    生产里「卫戍协议」被降成「卫戍」，搜回来的就变成看门狗了。
    """
    from . import generation as qq_generation

    import web_search
    async def _ask(prompt):
        return await qq_generation.call_openclaw(
            [{"role": "user", "content": prompt}],
            max_tokens=160, timeout=25, chat_fast=True, internal=True)
    from tool_intent import request_text
    plan_obj = await web_search.plan(request_text(text), context=context, llm=_ask)
    if preferred and web_search.query_keeps_entity(plan_obj, preferred):
        plan_obj = dict(plan_obj, query=str(preferred)[:50])
    return plan_obj


_SEARCH_FAIL_CN = {
    "entity_mismatch": "回来的没有一条是同一个东西",
    "no_answer": "对上了，但没有能回答这句话的证据",
}


def clip_report(text):
    """交货的整段长度收到面板那个「总字数上限」以内，且落在句子边界上。

    真正干活的是控制层的同名函数：水群档切它之前也会先过一遍这道顶，
    所以这里只是把同一个口径转给调用方，不留第二套算法。
    """
    import ceylan_control_runtime as _cr
    return _cr.clip_report(text)


# 真没办成时的那句交代。宁可土一点，也不能沉默：
# 沉默在群里读起来是「她懒得理我」，而不是「后台挂了」。
_OWED_FAIL_LINE = reply_policy.OWED_FAIL_LINES
# 云端 agent 今天常见的坏法是「回一句过程就断」；短到这个程度基本可以断定被截了。


async def _lookup_then_reply(user_key, text, group_id, speaker_id, speaker_nick,
                             intent, info, said=None, context="", silent=False):
    """慢查询挪到回复之后。

    为什么要这一层：wttr.in 最长 25 秒、Bing 抓取十几秒、云端起卦 40~60 秒，
    全都 await 在拼提示词的阶段。要「2.5 秒内先回一句」，就必须把它们从发话路径上摘掉，
    而不是把模型超时砍到 2.5 秒 —— 那只会让她开始吐罐头话。
    做法和画图、唱歌一样：本轮先自然接住，查到真东西再补一条。

    said：本轮她已经说出去的那句话（可变字典，主流程算完才填）。
    补不补必须拿它来判 —— 不然她看不见自己刚说了什么，
    明明查对了也会回 [[不补]]，明明说错了也不知道要更正。

    owed（点名办事）与顺嘴一查走两条完全不同的出口：
    前者必须交货、可以说到 300 字、迟了也得送给原来问的人；
    后者只是加分项，新轮次已经走远了就不该再插一句。
    """
    from . import autonomy as qq_autonomy
    from . import generation as qq_generation

    from tool_intent import local_state_query
    if said is not None and said.get("phase") in ("answered", "completed"):
        print("[本轮路由] 已提交普通回答或结果，不再执行后台查询", flush=True)
        return
    if intent == "search" and local_state_query(text):
        print("[查询路由] 本地状态已有真值，不启动联网或补发", flush=True)
        return
    if said is not None and said.get('phase') == 'waiting' and not said.get('delivered'):
        accepted = said.setdefault('accepted', asyncio.Event())
        try:
            await asyncio.wait_for(accepted.wait(), timeout=30)
        except asyncio.TimeoutError:
            print('[本轮路由] 等待提示未确认接受，不启动外部查询', flush=True)
            return
    # 交汇报要叫名字，不叫群名片：他知道对方是阿丁/主人。
    who = _call_name(group_id, speaker_id, speaker_nick)
    hint = ""
    local_answer = ""
    try:
        owed = bool((info or {}).get('committed')) or _lookup_is_owed(
            text, intent=intent,
            cloud=bool(qq_tool_requests._tool_plan(text, speaker_id=speaker_id,
                                  group_id=group_id).get("cloud")))
    except Exception as _oe:
        print("[交货判定] 失败 " + type(_oe).__name__, flush=True)
        owed = False
    if owed and _owed_already_delivered(user_key, text, speaker_id):
        print("[交货] 这件事已经交代过一遍了，不再重复", flush=True)
        return
    try:
        if intent == "weather":
            _city = (info or {}).get("city") or qq_tool_requests._home_city_name()
            _got = await qq_tool_requests._fetch_weather(_city,
                session='group:' + str(group_id) if group_id else str(user_key),
                visibility='group' if group_id else 'private')
            # 没查到就一个字都别提：上一句已经把人接住了，
            # 「刚翻了下也没翻出来」是把系统的中间状态发到群里。
            # —— 但这话只对「顺嘴一查」成立；点名问天气的，查不到也得说一声。
            from local_weather import render as _render_weather
            if _got or owed:
                local_answer = _render_weather(_city, _got, text)
            print("[天气] 后台查 %s -> %s" % (_city, "有" if _got else "无"), flush=True)
        elif intent == "divine":
            import toolkit
            name = qq_tool_requests._tool_plan(text, speaker_id=speaker_id, group_id=group_id).get("tool") or "zhouyi"
            result = await toolkit.run_agent_tool(name, text,
                session="group:" + str(group_id) if group_id else str(user_key),
                visibility="group" if group_id else "private")
            if result.get("ok") and result.get("text"):
                hint = toolkit.build_block(name, result, text)
        elif intent == "search":
            try:
                import web_search
                _q = str((info or {}).get('preferred') or '') or await search_query_or_fallback(text, who, context=context)
                if not _q and not owed:
                    return
                if not _q:
                    print("[搜索] 点名要查却没拿到查询词，按原句拆实体去查", flush=True)
                # 实体必须来自原话：查询词只决定「怎么搜」，不决定「搜的是谁」。
                # 生产事故：卫戍协议被好奇模块缩成「卫戍」，看门狗那页靠
                # 「协议/多人/支持/模式」这些泛词混过了相关性，她当知识记了下来。
                _plan_obj = await _search_plan(text, context=context, preferred=_q)
                _q = str(_plan_obj.get("query") or _q or "").strip()
                if not _q:
                    raise RuntimeError("没有可查的实体")
                _ent = str(_plan_obj.get("entity") or _q)[:24]
                print("[搜索] 她要查《%s》（实体=%s%s）"
                      % (_q[:24], _ent,
                         "，领域=" + str(_plan_obj.get("domain")) if _plan_obj.get("domain") else ""),
                      flush=True)
                _sr = await web_search.verified_search(
                    _plan_obj, limit=4,
                    session="group:" + str(group_id) if group_id else str(user_key),
                    visibility="group" if group_id else "private")
                _rs = _sr.get("results") or []
                _kb_saved = []
                # 搜回来的东西必须真在回答这句才补。verified_search 只交
                # 「实体、领域、回答要点全过」的条目，被拒的一条都不混进来。
                if _sr.get("ok") and _rs:
                    hint = ("\n\n【你查到的实时信息 · 照这个说，不许编】\n"
                            + web_search.build_search_block(_rs))
                    print("[搜索] %s -> %d 条（实体/领域/回答都过门，源=%s，看了 %d 条）"
                          % (_q[:24], len(_rs), _sr.get("source") or "?",
                             int(_sr.get("checked") or 0)), flush=True)
                    try:
                        import knowledge_base as _kb
                        _sn = [(_it.get("snippet") or "").strip() for _it in _rs[:3]]
                        _sn = [x for x in _sn if x]
                        if len(" ".join(_sn)) >= 40:
                            # 值不值得记、算哪一类，让她判一次再写
                            _r = await qq_memory_workers._kb_judge(
                                _kb, _ent, (_rs[0].get("title") or _ent),
                                " ".join(_sn)[:400], _sr.get("source") or "")
                            if _r.get("saved"):
                                _kb_saved = [_ent]
                            else:
                                print("[知识库] 没记下（%s）" % (_r.get("reason") or "?"),
                                      flush=True)
                    except Exception:
                        pass
                    qq_autonomy._world_note("search", _ent,
                                "记住了" if _kb_saved else "看了但没记",
                                detail=str((_rs[0] or {}).get("title") or "")[:120],
                                scene="group" if group_id else "private",
                                ref=str(_sr.get("source") or ""))
                    # 她自己开口要查、而且真查到了东西 —— 这条好奇就算满足了。
                    # 记没记进知识库是另一回事（她判「不值得记」也算搞懂了）。
                    qq_autonomy._curiosity_learn(_ent, True, _kb_saved,
                                     origin_session='group:' + str(group_id) if group_id else str(user_key),
                                     visibility='group' if group_id else 'private',
                                     requester_qq=str(speaker_id or ''),
                                     event_ids=qq_delivery._scene_events(
                                         'group:' + str(group_id) if group_id else user_key))
                else:
                    _why = _SEARCH_FAIL_CN.get(str(_sr.get("reason") or ""),
                                               "没查到能对上的东西")
                    print("[搜索] %s -> 不补（%s，看了 %d 条）"
                          % (_q[:24], _why, int(_sr.get("checked") or 0)), flush=True)
                    qq_autonomy._world_note("search", _ent, "查到的对不上",
                                detail=_why, scene="group" if group_id else "private",
                                ref=str(_sr.get("source") or ""))
                    # 她亲口承认「不知道」却没查到 —— 这是好奇最自然的来源，
                    # 以前这个信号直接扔掉，于是她永远不知道自己错过什么
                    qq_autonomy._curiosity_learn(_ent, False,
                                     event_ids=qq_delivery._scene_events(
                                         'group:' + str(group_id) if group_id else user_key))
            except Exception as _se:
                print("[搜索] 后台查失败 " + type(_se).__name__, flush=True)
    except Exception as _e:
        print("[后台查询] 异常 " + type(_e).__name__, flush=True)

    # 静默档：只查、只把搜到的写进知识库（前面的 _kb_judge 已跑），一个字都不回。
    # 她自己感兴趣的查询本来没人问，能接上话是锦上添花，接不上就继续水群。
    if silent:
        return
    if not owed and not (hint or local_answer):
        return
    # 等本轮那句先落地再来判（正常都在 1 秒内就绪，这里只是兜住顺序）
    _already = ""
    for _ in range(20):
        _already = str((said or {}).get("text") or "").strip()
        if _already and (said or {}).get("delivered"):
            break
        await asyncio.sleep(0.3)
    if said is not None and not said.get("delivered") and not owed:
        print("[后台查询] 原回复未确认接受，本轮不补", flush=True)
        return
    if not owed and said is not None and said.get("version") != qq_delivery._TURN_VERSIONS.get(user_key, 0):
        # 这条闸门只管「顺嘴查到的小东西」：话头早过去了，再插一句就是抢话。
        # 点名办事的绝不能走这儿 —— 群消息每来一条 version 就 +1，
        # 105 秒的卦算完必然「过时」，于是答应的事永远没回音。
        print("[后台查询] 顺嘴查的，迟了就不补了", flush=True)
        return
    delivery_started = False
    _is_direct = (
        (info or {}).get("channel") == "direct_chat"
        or (said or {}).get("channel") == "direct_chat"
    )
    _direct_reply_to = str(
        (info or {}).get("direct_msg_id") or (said or {}).get("direct_msg_id") or ""
    )
    try:
        if local_answer:
            ans = local_answer
        elif owed:
            ans = await qq_generation.call_openclaw(
                [{"role": "system", "content": qq_prompting.get_system_prompt()},
                 {"role": "user", "content":
                  "刚才「" + who + "」点名让你办这件事：\n"
                  + str(text)[:200] + "\n\n"
                  + ("你先应了一句：\n「" + _already[:160] + "」\n那句不再重复。\n\n"
                     if _already else "")
                  + ("结果在你手里：" + hint + "\n\n" if hint
                     else "结果没拿回来 —— 工具没产出、或者查到的东西对不上你要答的。\n\n")
                  + "现在去跟「" + who + "」交代。只有一种情况可以说完：\n"
                  + "- 拿到了：直接说结论和你是怎么看出来的，让人能照着用；\n"
                  + "- 没拿到：照实说这次没成、卡在哪，想再来一次就说再来一次；\n"
                  + "不许编结果，不许提后台、超时、工具这些词，也不许说「很抱歉给您带来不便」。"
                  + "要叫人就直接喊名字，别在名字前面打 @ —— 打出来的 @ 不会真的提醒他，"
                  + "看着像个假 mention。"}],
                # 交货不抢时间：第一句「等我看看牌」早就发出去了，这一句晚十几秒没人等，
                # 但把 126 到 2000 字的结果真读明白再说，值这十几秒 ——
                # 开着 chat_fast 实测她交过 66 个字，那不算短，算没交货。
                max_tokens=1200, timeout=180, report=True)
            ans = clip_report(scrub_silence(strip_emoji(ans or "")).strip())
            if not qq_generation._lane_answer_usable(ans, 400):
                # 模型挂掉时回的是兜底句，那句既不是交货也不是人话 —— 换成一句实在的「没成」。
                ans = _OWED_FAIL_LINE.get(intent) or _OWED_FAIL_LINE["search"]
                print("[交货] 汇报生成失败，改用一句实在的交代", flush=True)
        else:
            ans = await qq_generation.call_openclaw(
                [{"role": "system", "content": qq_prompting.get_system_prompt()},
                 {"role": "user", "content":
                  "刚才有人（" + who + "）问：\n" + str(text)[:200] + "\n\n"
                  + ("你这轮已经回过一句了：\n「" + _already[:160] + "」\n那条不再提、不再重复。\n\n"
                     if _already else "")
                  + "现在手里有刚查到的：" + hint + "\n\n"
                  "只回答一件事：这些够不够让你再开口一次。\n"
                  "- 够（能补上你刚说漏的、说错的，或对方要的确切数字/名字/结果）："
                  "就直接说结论，像本来就知道 —— 别提搜索、别提「刚翻了」「查了半天」、"
                  "别解释刚才为什么要查；说错了就自然改过来，别道歉别念旧账；\n"
                  "- 不够（跟你已经说的是一回事、或这点东西不值得再发一条）："
                  "只输出 [[不补]]。"}],
                max_tokens=500, timeout=120, chat_fast=True)
            ans = scrub_silence(strip_emoji(ans or "")).strip()
            # 「[[不补]]」是她说「这次不值得再开口」的出口，别把它当成一条消息发出去
            if "不补" in ans or not qq_generation._lane_answer_usable(ans, 600):
                return
            if said is not None and said.get("version") != qq_delivery._TURN_VERSIONS.get(user_key, 0):
                print("[后台查询] 生成期间新轮次到来，取消补发", flush=True)
                return
        if _is_direct:
            import direct_chat as _dc_mod
            import ceylan_control_runtime as _ccr_dc
            from outgoing_sanitize import strip_control_markers as _scm_dc
            _cleaned_ans = _scm_dc(ans or "").strip() or ans
            try:
                _bubbles = _ccr_dc.split_bubbles(_cleaned_ans) if _cleaned_ans else []
            except Exception:
                _bubbles = [_cleaned_ans] if _cleaned_ans else []
            if _cleaned_ans and not _bubbles:
                _bubbles = [_cleaned_ans]
            delivery_started = True
            _dc_added = _dc_mod.append_assistant_bubbles(_bubbles, reply_to=_direct_reply_to)
            accepted = bool(_dc_added)
            if accepted:
                _rows_dc = qq_history.histories[user_key]
                if not _rows_dc or _rows_dc[-1] != ("assistant", _cleaned_ans):
                    _rows_dc.append(("assistant", _cleaned_ans))
                    qq_history.touch_history(user_key)
                    try:
                        import history_log as _hl_dc
                        _hl_dc.append(user_key, "assistant", _cleaned_ans)
                    except Exception:
                        pass
                    qq_history.save_histories()
        else:
            ws = qq_transport._BRIDGE_WS.get("ws")
            if ws is None:
                print("[交货] 没有可用连接，%s 的结果发不出去" % intent, flush=True)
                return
            if group_id:
                if str(group_id) in qq_settings.BLOCKED_GROUP_IDS:
                    return
                if not owed:
                    latest = [m for m in list(qq_history.group_message_cache.get(str(group_id), []))[-12:]
                              if not m.get("is_bot")]
                    if latest and str(latest[-1].get("user_id")) != str(speaker_id):
                        print("[后台查询] 话题已换人，不往群里补旧消息", flush=True)
                        return
                # 点名办事的：即使话头已经翻过去，也要把结果送给原来问的人
                delivery_started = True
                accepted = await qq_delivery.send_group_msg(ws, group_id, speaker_id or None, ans,
                                                mention=False, report=owed)
            else:
                delivery_started = True
                accepted = await qq_delivery.send_private_msg(
                    ws, speaker_id or str(user_key).replace("private-user-", ""), ans, report=owed)
        if accepted is True:
            if owed:
                _owed_mark_delivered(user_key, text, speaker_id)
            print("[%s] 已确认接受（%s，%d 字）"
                  % ("交货" if owed else "后台查询", intent, len(ans)), flush=True)
        else:
            print("[%s] 未确认接受（%s）" % ("交货" if owed else "后台查询", intent), flush=True)
    except Exception as _se2:
        print("[后台查询] 补发失败 " + type(_se2).__name__, flush=True)
        if owed and not delivery_started and _is_direct:
            line = _OWED_FAIL_LINE.get(intent) or _OWED_FAIL_LINE['search']
            try:
                import direct_chat as _dc_err
                if _dc_err.append_assistant_bubbles([line], reply_to=_direct_reply_to):
                    _owed_mark_delivered(user_key, text, speaker_id)
            except Exception as exc:
                print('[交货] 失败交代也未确认接受 ' + type(exc).__name__, flush=True)
            return
        ws = qq_transport._BRIDGE_WS.get('ws')
        if owed and not delivery_started and ws is not None:
            line = _OWED_FAIL_LINE.get(intent) or _OWED_FAIL_LINE['search']
            try:
                if group_id:
                    ok = await qq_delivery.send_group_msg(ws, group_id, speaker_id or None, line,
                                              mention=False, report=True)
                else:
                    ok = await qq_delivery.send_private_msg(ws, speaker_id or str(user_key).replace('private-user-', ''),
                                                line, report=True)
                if ok:
                    _owed_mark_delivered(user_key, text, speaker_id)
            except Exception as exc:
                print('[交货] 失败交代也未确认接受 ' + type(exc).__name__, flush=True)
