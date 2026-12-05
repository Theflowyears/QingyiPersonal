"""Memory retention, consolidation and usage workers."""

import asyncio
import ceylan_runtime
import json
import llm_router
import os
import re
import time
from project_config import BOT_ALL_NAMES
from project_config import BOT_SELF_NAME
from . import history as qq_history
from . import prompting as qq_prompting
from . import settings as qq_settings
from . import transport as qq_transport
from . import vision as qq_vision


def build_group_memory_context(group_id, query="", budget=None):
    """给提示词用的群长期记忆。

    优先用结构化条目按相关度挑选（不会因为整体太长就把前面的条目切掉）；
    条目库为空时退回旧的摘要文本。
    """
    group_id = str(group_id)
    try:
        import group_memory_store as _gms
        ctx = _gms.build_context(group_id, query=query,
                                 budget=int(budget if budget is not None else qq_settings.GROUP_MEMORY_CONTEXT_MAX_CHARS))
        if ctx or _gms.get_entries(group_id):
            return ctx
    except Exception as e:
        print("[群事实库] 读取上下文失败 " + str(e)[:60], flush=True)

    text = (qq_history.group_memory_summary.get(group_id) or "").strip()
    if not text:
        return ""
    if len(text) > qq_settings.GROUP_MEMORY_CONTEXT_MAX_CHARS:
        text = text[-qq_settings.GROUP_MEMORY_CONTEXT_MAX_CHARS:]
    return text


@ceylan_runtime.guard(False)
def _aliases_for(entry_text, topic, raw_window, limit=4):
    """从用户原话里挑「说的明明是同一件事、但用词和正文不一样」的那些说法。

    LLM 起的话题名（「赤合金使用建议」）永远整词命中不了用户原话
    （「赤合金太贵了」），而打分最重的一项正是 topic 整词命中 ——
    等于那 8 分常年拿不到。别名把用户自己的说法补上。
    """
    try:
        import text_tokens as _tt
        own = set(_tt.content_words(str(topic or "") + " " + str(entry_text or "")))
        if not own:
            return []
        out = []
        for line in re.split("[。！？!?；;]+", str(raw_window or "").replace(chr(10), " ")):
            lw = _tt.content_words(line)
            if not lw or not (set(lw) & own):
                continue        # 这句和这条记忆没关系
            for w in lw:
                if w in own or len(w) > 12:
                    continue    # 正文里本来就有的词，索引已经覆盖
                if w not in out:
                    out.append(w)
                if len(out) >= limit:
                    return out
        return out
    except Exception:
        return []


async def compact_group_memory_once(group_id, force=False):
    async with ceylan_runtime.conversation_lock("group-memory:" + str(group_id)):
        return await _compact_group_memory_locked(group_id, force=force)


async def _compact_group_memory_locked(group_id, force=False):
    from . import generation as qq_generation

    group_id = str(group_id)

    last_seq = int(qq_history.group_memory_last_seq.get(group_id, 0))
    old_summary = (qq_history.group_memory_summary.get(group_id) or "").strip()

    raw_text, max_seq, new_count = qq_history.format_messages_for_memory(
        group_id, since_seq=last_seq, limit=qq_settings.GROUP_MEMORY_RAW_LIMIT, from_start=True,
    )
    if force and not new_count:
        # 没有增量时，手动整理可以重看最近一批。
        raw_text, max_seq, new_count = qq_history.format_messages_for_memory(
            group_id, limit=qq_settings.GROUP_MEMORY_RAW_LIMIT,
        )

    if not raw_text.strip():
        print("[群长期记忆] group=%s 没有可整理的聊天记录" % group_id, flush=True)
        return False

    if not force and new_count < qq_settings.GROUP_MEMORY_MIN_NEW_MESSAGES:
        print(
            f"[群长期记忆] group={group_id} new_count={new_count}, skip",
            flush=True
        )
        return False
    shown_seqs = {int(seq) for seq in re.findall(r"^seq=(\d+) \[", raw_text, re.M)}
    sources = {row.get("seq"): row["event_id"] for row in qq_history.group_message_cache.get(group_id, [])
               if row.get("seq") in shown_seqs and row.get("event_id") and not row.get("is_bot")}

    # 名册：写进压缩提示词，并用于输出后校正，防止摘要里冒出群名片
    _roster_lines = []
    _nick2call = {}
    try:
        import member_memory as _mmC
        for _c, _u, _n in _mmC.roster(group_id, limit=20):
            _line = "- 「" + _c + "」"
            if _n:
                _line += "（群名片：" + _n + "）"
                if _n and _n != _c:
                    _nick2call[_n] = _c
            try:
                _rel_c = _mmC.relation_of(group_id, _u)
                if _rel_c:
                    _line += " ← " + _rel_c
            except Exception:
                pass
            _roster_lines.append(_line)
    except Exception:
        pass
    _roster_block = ""
    if _roster_lines:
        _roster_block = ("\n【本群固定称呼 · 摘要里必须用这些名字】\n"
                         + "\n".join(_roster_lines)
                         + "\n群名片只是 QQ 显示名，不是称呼。写摘要时一律用「」里的名字，"
                           "不许直接用群名片，也不许自己造简称。\n")

    # 先看现有条目，让模型知道哪些已经有了（只用于判断是否矛盾）
    try:
        import group_memory_store as _gms
        # 矛盾判断看最近 20 条。以前 12 条太窄——「阿乙改名了」这种更新
        # 撞在窗口外就会重复记一条。20 条 ≈ 1600 字输入，压缩是后台任务
        # （deepseek-flash，缓存命中 95%），不占群聊响应时间。
        # 再宽就危险：给 40 条时模型会忍不住全部重述，一次吐 9000+ token。
        _existing = [entry for entry in _gms.get_entries(group_id)
                     if entry.get("status") != "pending_review"][-20:]
    except Exception:
        _existing = []
    _existing_txt = ""
    if _existing:
        _lines = []
        for _e in _existing:
            _lines.append("id=%s [%s] %s" % (_e.get("id"), _e.get("topic"), str(_e.get("text"))[:70]))
        _existing_txt = "\n".join(_lines)

    prompt = f"""
你是QQ群"{BOT_SELF_NAME}"的长期记忆记录员。

你的工作不是重写摘要，而是从新增聊天里抠出新的长期事实，追加到记忆库。
记忆库只增不减：写入须证据优先，不确定不写。
用户自述按说话人归属，写明成员身份；不同成员不可合并，不把甲的信息记到乙名下。
不把助手的猜测、计划、承诺、自称完成当作既成事实或工具成功；完成或成功须有独立结果证据。
引用、转述、玩笑、角色扮演不记为说话人的本人事实；约定须有当事人明确确认，未完成的不得写成已完成。
不把助手高频口癖提炼为用户偏好或强制表达指令，重复出现不等于用户认同。

要求：
1. 只提取长期有用的：人的身份/偏好/关系、反复出现的事、约定、梗、群里的结论。
   不要提取寒暄、情绪、一次性玩笑、刷屏。
2. 每条独立成句，20 到 60 字，要能单独读懂（写明是谁）。
2.5 【提到你自己时一律写「{BOT_SELF_NAME}」】。
   群里有人用任何一个触发词叫你，那些都是你，但写进记忆时统一写「{BOT_SELF_NAME}」，
   不要写成触发词里的其他别名，否则以后读到会以为是另一个人。
3. 【绝不删除】已有条目一条都不许丢，**也不要在输出里重复它们**——
   输出里只放这一批新增的事实和确实需要覆盖的，已有但没变的一条都别写。
3.5 不要记录反复出现的口头禅、吃的梗（虾、白饭、黄焖鸡、开饭这类叫卖式的玩笑）。
    这类内容已经有专门的一条概括了，再记就是噪音。除非这条闲聊里带了别的新事实。
4. 只有当新信息和某条已有条目直接矛盾时，才把它放进 supersede，并给出更新后的说法。
   不矛盾就只新增，不要动旧的。
5. 如果这批聊天没有新东西，new 和 supersede 都返回空数组。
6. 只输出 JSON，不要解释，不要代码块。

输出格式：
{{"new": [{{"topic": "人名或话题", "text": "一句话事实", "source_seqs": [实际引用的seq]}}], "supersede": [{{"id": "已有条目id", "text": "待核对的说法", "source_seqs": [实际引用的seq]}}]}}
每条只填真正支持它的 seq，不能把整批聊天当作一条事实的来源。

【已有条目】（只用于判断是否矛盾；id 用于 supersede）
{_roster_block}
{_existing_txt if _existing_txt else "（暂无）"}

【新增聊天记录】
{raw_text}

只输出 JSON：
"""

    messages = [
        {"role": "system", "content": "你是群聊长期记忆记录员，只输出严格 JSON，不输出解释。"},
        {"role": "user", "content": prompt},
    ]

    # 用摘要模型（deepseek-flash）而不是对话模型（qwen）：
    # qwen 在这个任务上不守 max_tokens，给 1200 能吐出 9000+ token 把已有条目重述一遍，
    # 又慢又贵，还会跟对话请求抢配额。
    try:
        _summarizer = None
        try:
            import llm_router as _lr
            _summarizer = _lr.get_summary_model()
        except Exception:
            _summarizer = None
        if _summarizer is not None:
            raw_out = await llm_router.call_llm(messages, _summarizer,
                                                max_tokens=1200, timeout=300)
        else:
            raw_out = await qq_generation.call_openclaw(messages, max_tokens=1200, timeout=600, internal=True)
    except Exception as e:
        print(f"[群长期记忆压缩失败] group={group_id} error={e}", flush=True)
        return False

    text = (raw_out or "").strip()
    _fence = chr(96) * 3
    text = text.replace(_fence + "json", "").replace(_fence, "").strip()
    _a = text.find("{")
    _b = text.rfind("}")
    got = None
    if _a >= 0 and _b > _a:
        try:
            got = json.loads(text[_a:_b + 1])
        except Exception:
            pass
    if (not isinstance(got, dict) or not all(isinstance(got.get(key), list)
            for key in ("new", "supersede"))):
        print("[群长期记忆] 摘要结果格式无效，保留游标以便重试", flush=True)
        return False
    if any(not isinstance(row, dict) or not isinstance(row.get("text"), str)
           or not row["text"].strip() for key in ("new", "supersede") for row in got[key]):
        print("[群长期记忆] 摘要存在不完整条目，保留游标以便重试", flush=True)
        return False
    def row_sources(item):
        seqs = item.get("source_seqs")
        if not isinstance(seqs, list):
            return []
        return list(dict.fromkeys(sources[s] for s in seqs if type(s) is int and s in sources))

    def _fix_names(t):
        for _nick, _call in sorted(_nick2call.items(), key=lambda x: -len(x[0])):
            if _nick and _nick != _call:
                t = t.replace(_nick, _call)
        return t

    added = 0
    review_count = 0
    existing_ids = {str(e.get("id") or "") for e in _existing}
    try:
        import group_memory_store as _gms2
        for item in (got.get("new") or []):
            _t = _fix_names(str(item.get("text") or "").strip())
            _topic = str(item.get("topic") or "其他").strip()
            evidence = row_sources(item)
            status = "active" if evidence else "pending_review"
            if not _gms2.add_entry(group_id, _topic, _t, aliases=_aliases_for(_t, _topic, raw_text),
                                   status=status, source_event_ids=evidence):
                return False
            if evidence:
                added += 1
            else:
                review_count += 1
        for item in (got.get("supersede") or []):
            _eid = str(item.get("id") or "").strip()
            _t = _fix_names(str(item.get("text") or "").strip())
            # The summarizer can report conflicting claims, but cannot replace an
            # attributed fact on its own. Keep the competing claim as a separate record.
            if _eid in existing_ids and _t:
                if not _gms2.add_entry(group_id, "待核对", _t,
                                       aliases=_aliases_for(_t, "待核对", raw_text), status="pending_review",
                                       source_event_ids=row_sources(item)):
                    return False
                review_count += 1
        summary = _gms2.render_summary(group_id)
        print("[群事实库] group=%s 新增 %d 条，待核对 %d 条，现有 %d 条"
              % (group_id, added, review_count, len(_gms2.get_entries(group_id))), flush=True)
    except Exception as e:
        print("[群事实库] 写入失败 " + str(e)[:100], flush=True)
        return False

    old_update = qq_history.group_memory_last_update_ts.get(group_id, 0)
    qq_history.group_memory_summary[group_id] = summary or old_summary
    qq_history.group_memory_last_seq[group_id] = max(last_seq, max_seq)
    qq_history.group_memory_last_update_ts[group_id] = time.time()

    if qq_history.save_group_memory_state() is False:
        qq_history.group_memory_summary[group_id] = old_summary
        qq_history.group_memory_last_seq[group_id] = last_seq
        qq_history.group_memory_last_update_ts[group_id] = old_update
        return False

    print(
        f"[群长期记忆已更新] group={group_id} new_count={new_count} "
        f"last_seq={max_seq} summary_len={len(summary)}",
        flush=True
    )

    return True


def _seg_text(segs):
    """从 OneBot 消息段里抠文字。"""
    out = []
    for seg in (segs or []):
        if not isinstance(seg, dict):
            continue
        tp = seg.get("type")
        d = seg.get("data") or {}
        if tp == "text":
            out.append(str(d.get("text") or ""))
        elif tp == "image":
            out.append("[图片]")
    return "".join(out).strip()


async def prime_group_cache_from_history(group_id, count=140):
    """重启后 group_message_cache 是空的，主动从 NapCat 拉历史补上。

    不补的话，群记忆压缩永远"没有可整理的聊天记录"，
    面板上也就一直看不到自动更新。
    """
    gid = str(group_id)
    try:
        import napcat_channel
        if len(list(qq_history.group_message_cache.get(gid) or [])) >= 5:
            return len(list(qq_history.group_message_cache.get(gid) or []))
        resp = await napcat_channel.channel.call(
            "get_group_msg_history",
            {"group_id": int(gid), "count": int(count)},
            timeout=30.0)
        msgs = ((resp or {}).get("data") or {}).get("messages") or []
        if not msgs:
            print("[历史补缓存] group=%s 拉不到历史" % gid, flush=True)
            return 0
        cache = qq_history.group_message_cache[gid]
        cache.clear()
        added = 0
        for m in msgs:
            try:
                seq = int(m.get("message_id") or 0)
                sender = m.get("sender") or {}
                uid = str(sender.get("user_id") or "")
                nick = str(sender.get("card") or sender.get("nickname") or uid)
                txt = _seg_text(m.get("message")) or str(m.get("raw_message") or "")
                # 机器人自己的消息：用昵称判断（没有全局 self_id 可用）
                is_bot = (        (nick and str(nick).strip() in BOT_ALL_NAMES)        or (uid and uid == qq_transport._SELF_QQ_ID)    )
                ts = ""
                if m.get("time"):
                    ts = time.strftime("%H:%M", time.localtime(int(m.get("time"))))
                cache.append({"seq": seq, "is_bot": is_bot, "nickname": nick,
                              "user_id": uid, "text": txt, "time": ts,
                              "ts": float(m.get("time") or 0),
                              "message_id": m.get("message_id"), "image_urls": []})
                added += 1
            except Exception:
                continue
        print("[历史补缓存] group=%s 补入 %d 条" % (gid, added), flush=True)
        return added
    except Exception as e:
        print("[历史补缓存] 失败 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        return 0

PERSONA_GROWTH_INTERVAL_SECONDS = int(os.getenv("PERSONA_GROWTH_INTERVAL_SECONDS", "3600"))


async def _persona_llm(prompt):
    """人格整理专用调用：要它稳定吐 JSON，给足 token。

    max_tokens 曾经只有 800：整理器要一次吐 7 个字段，800 会被拦腰截断，
    json.loads 失败后静默"变化=无"，整点整理实际上什么都没学到。
    实测完整输出约 2.2k 字符，这里留到 2400 token。
    """
    from . import generation as qq_generation

    return await qq_generation.call_openclaw(
        [{"role": "user", "content": prompt}],
        max_tokens=2400, timeout=180, chat_fast=True
    )


WHISPER_MEM_MARK = os.path.join(qq_history.MEMORY_DIR, "whisper_mem_mark.json")


def _whisper_mark():
    try:
        if os.path.isfile(WHISPER_MEM_MARK):
            with open(WHISPER_MEM_MARK, encoding="utf-8") as f:
                return (json.load(f) or {}).get("since") or 0
    except Exception:
        pass
    return 0


def _save_whisper_mark(ts):
    try:
        os.makedirs(os.path.dirname(WHISPER_MEM_MARK), exist_ok=True)
        with open(WHISPER_MEM_MARK, "w", encoding="utf-8") as f:
            json.dump({"since": float(ts)}, f)
    except Exception:
        pass


async def whisper_memory_worker():
    """每 3 小时：把悄悄话里值得记的东西，写进她的人格档案。"""
    await asyncio.sleep(600)
    while True:
        try:
            import whisper
            import persona_growth
            since = _whisper_mark()
            rows = [c for c in (whisper.snapshot().get("chat") or [])
                    if float(c.get("ts") or 0) > since]
            if len(rows) < 4:
                print("[悄悄话] 新对话不足（%d 条），跳过" % len(rows), flush=True)
            else:
                body = "\n".join(
                    ("主人：" if c.get("role") == "father" else "你：") + str(c.get("text") or "")[:120]
                    for c in rows[-30:]
                )
                prompt = (
                    "下面是你和主人私聊的悄悄话（只有你们俩看得到）。\n"
                    "请挑出**值得长期记住**的内容，输出 JSON：\n"
                    '{"facts": [], "experiences": []}\n'
                    "- facts：关于主人或世界的确定事实（比如主人的喜好、住哪、最近在忙什么）\n"
                    "- experiences：你们之间真正发生过的事（他夸了你什么、你陪他做了什么）\n"
                    "- 每条 30 字内；只写有依据的，没有就给空数组；不要写愿望残渣。\n\n"
                    "对话：\n" + body
                )
                raw = await _persona_llm(prompt)
                text = str(raw or "").strip()
                a, b = text.find("{"), text.rfind("}")
                got = {}
                if a >= 0 and b > a:
                    try:
                        got = json.loads(text[a:b + 1]) or {}
                    except Exception:
                        got = {}
                n = 0
                for k in ("facts", "experiences"):
                    for it in (got.get(k) or []):
                        t = str(it or "").strip()
                        if not t or len(t) > 120:
                            continue
                        try:
                            if k == "facts":
                                persona_growth.record_fact(t)
                            else:
                                persona_growth.record_experience(t)
                            n += 1
                        except Exception:
                            pass
                if n:
                    print("[悄悄话] 写入记忆 %d 条" % n, flush=True)
                _save_whisper_mark(max([float(c.get("ts") or 0) for c in rows] + [since]))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("[悄悄话] 记忆整理失败 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        await asyncio.sleep(3 * 3600)


async def periodic_persona_growth():
    """每小时整理一次：把这段时间的对话吃进人格档案。"""
    await asyncio.sleep(180)

    while True:
        try:
            import persona_growth
            res = await persona_growth.consolidate(_persona_llm)
            if not res.get("ok"):
                print("[人格] 本轮无更新：%s（新对话 %d 条）"
                      % (res.get("reason", "?"), res.get("count", 0)), flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("[人格] 主循环错误 " + type(e).__name__ + ": " + str(e)[:100], flush=True)
        await asyncio.sleep(PERSONA_GROWTH_INTERVAL_SECONDS)

async def periodic_memory_usage_rollup():
    """把记忆使用日志汇成使用账（哪条被用过、几次、多久没用）。

    第 1 批只做观测；第 4 批改打分、第 5 批做归档时，读的就是这份账。
    先跑一次再睡，否则启动后要等一整个间隔才有数据。
    """
    await asyncio.sleep(20)

    while True:
        try:
            import memory_usage
            if memory_usage.ENABLED:
                res = memory_usage.aggregate()
                print("[记忆仪表] 聚合 %s｜累计记过 %d 条｜天数 %d"
                      % ("ok" if res.get("ok") else "失败",
                         res.get("keys", 0), res.get("days", 0)), flush=True)
            # 顺手清自己的流水：activity_log 有 KEEP_DAYS，但没人调 prune
            # 它就只是个常数，日志会一直涨到磁盘满
            try:
                import activity_log as _al
                gone = _al.prune()
                if gone:
                    print("[活动流水] 清掉 %d 个过期文件" % gone, flush=True)
            except Exception:
                pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("[记忆仪表] 聚合异常 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        await asyncio.sleep(int(os.getenv("MEMORY_USAGE_ROLLUP_SECONDS", "18000")))


_SELFMODEL_LEGACY_DONE = False


async def periodic_memory_archive():
    """老化：把「很久没被用上」的记忆归档 —— 但一条都不删。

    顺手做一件一次性的事：知识库老条目没有类别，读的时候全被兜成「其他」，
    配额一涨它们就成批被降级，等于老记忆被无声挤掉。补完就不再重复。
    """
    global _SELFMODEL_LEGACY_DONE
    await asyncio.sleep(120)      # 让开机那批任务先跑完，别抢启动窗口
    backfilled = False

    while True:
        try:
            import memory_archive as _march
            # 归档对象 = 真的有长期记忆的那些群。
            # 没有 PATROL_GROUPS 这个常量（写错就会静默抛异常、然后一条都不归档），
            # 群事实库自己的 groups 才是权威名单，消息缓存只作补充。
            gids = set()
            try:
                import group_memory_store as _gma
                gids |= {str(k) for k in ((_gma._load().get("groups") or {})).keys()}
            except Exception:
                pass
            gids |= {str(k) for k in (qq_history.group_message_cache or {}).keys()}
            for gid in list(gids)[:8]:
                res = _march.archive_stale(store="group_facts", group_id=gid,
                                          unused_days=int(os.getenv(
                                              "MEMORY_ARCHIVE_UNUSED_DAYS", "60")))
                if res.get("archived"):
                    print("[归档] 群 %s 归档 %d/%d 条（未删除）"
                          % (gid, res.get("archived"), res.get("scanned")), flush=True)
            # 阶段1：旧人格条目一次性搬进认知账本（保守迁移、幂等；失败不影响其它任务）
            if not _SELFMODEL_LEGACY_DONE:
                try:
                    import self_model as _smx
                    import persona_store as _psx
                    import persona_growth as _pgx
                    _rows = _psx.all_rows()
                    _r = _smx.import_legacy(
                        _rows, self_view=str((_pgx.load() or {}).get("self_view") or ""))
                    _SELFMODEL_LEGACY_DONE = True
                    print("[认知] 旧档案迁移 %s（%d 条）"
                          % ("跳过" if _r.get("skipped") else "完成", _r.get("added", 0)),
                          flush=True)
                except Exception as _lme:
                    print("[认知] 旧档案迁移失败 " + type(_lme).__name__, flush=True)
            if not backfilled:
                import knowledge_base as _kbc
                todo = [x for x in _kbc.raw_items()
                        if not str(x.get("category") or "").strip()
                        and str(x.get("status") or "active") == "active"]
                if todo:
                    r = await asyncio.to_thread(
                        _march.backfill_categories,
                        [x for x in _kbc.load() if _kbc.is_active(x)],
                        _member_llm)
                    print("[归档] 类别回填 共%d 完成%d 跳过%d 失败%d"
                          % (r.get("total", 0), r.get("done", 0),
                             r.get("skipped", 0), r.get("failed", 0)), flush=True)
                    backfilled = True
            st = _march.stats()
            if st.get("group_facts"):
                print("[归档] 现状 %s" % str(st)[:220], flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("[归档] 主循环异常 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        await asyncio.sleep(int(os.getenv("MEMORY_ARCHIVE_INTERVAL_SECONDS", "21600")))


async def periodic_group_memory_compaction():
    await asyncio.sleep(30)

    while True:
        try:
            # 先跑一次再睡：否则启动后要等 2 分钟 + 一整个间隔才第一次更新
            # 缓存 + 已有记忆的群，都算候选（重启后缓存是空的，得靠后者兜底）
            group_ids = set(qq_history.group_message_cache.keys()) | set(qq_history.group_memory_summary.keys())
            group_ids = [gid for gid in group_ids if gid not in qq_settings.BLOCKED_GROUP_IDS]
            group_ids = list(group_ids)

            if qq_settings.PERIODIC_REVIEW_GROUPS:
                group_ids = [gid for gid in group_ids if gid in qq_settings.PERIODIC_REVIEW_GROUPS]

            group_ids = group_ids[:qq_settings.MAX_GROUPS_PER_REVIEW]

            for group_id in group_ids:
                gid = str(group_id)
                # 缓存太少就先从 NapCat 补历史（重启后缓存是空的）
                have = len(list(qq_history.group_message_cache.get(gid) or []))
                if have < 20:
                    added = await prime_group_cache_from_history(gid, count=140)
                    print("[群记忆] group=%s 缓存 %d 条，补入 %d 条" % (gid, have, added), flush=True)
                # 按 last_seq 增量整理：只有新增消息达到阈值才调摘要模型，避免空跑烧 token；
                # 面板手动"刷新"仍走 force=True。
                # 索引待重建就在后台补，别让它落到对话里
                try:
                    import group_memory_store as _gms2
                    _gms2.rebuild_if_pending()
                except Exception:
                    pass
                # 归档较旧的条目，保留原文和来源。
                try:
                    import group_memory_store as _gms
                    _cr = _gms.compress(gid)
                    if _cr.get("archived"):
                        print("[群记忆] group=%s 归档旧条目 %d 条，原文已保留"
                              % (gid, _cr["archived"]), flush=True)
                except Exception as _ce:
                    print("[群记忆] 压缩失败 " + type(_ce).__name__, flush=True)
                ok = await compact_group_memory_once(gid, force=False)
                print("[群记忆] group=%s 本轮%s" % (gid, "已写入" if ok else "跳过"), flush=True)
                await asyncio.sleep(2)

        except asyncio.CancelledError:
            raise

        except Exception as e:
            print(f"[群长期记忆主循环错误] {e}，60秒后继续", flush=True)
            await asyncio.sleep(60)
            continue
        await qq_prompting._config_aware_sleep(lambda: qq_settings.GROUP_MEMORY_COMPACT_INTERVAL_SECONDS)



# 人格开关：whale=内置示例人格（默认），generic=通用助手


async def _kb_judge(_kb, key, title, summary, source=""):
    """让她判一下这条查证结果值不值得记、算哪一类，再写进知识库。

    判定通道坏掉时 knowledge_base 内部会退回机械门禁 ——
    绝不能因为判不了就静默不记，那是库一直空着却没人发现的原因。
    """
    try:
        return await _kb.judge_and_remember(key, title, summary,
                                           source=source, llm=_member_llm)
    except Exception as e:
        print("[知识库] 判定入口异常 " + type(e).__name__ + "，退回直接写", flush=True)
        try:
            return {"saved": bool(_kb.remember(key, title, summary, source=source)),
                    "reason": "判定入口异常，已按机械门禁写"}
        except Exception:
            return {"saved": False, "reason": "写入也失败"}


def _covered_memory_texts():
    """更高优先级的库里已经讲了什么 —— 给群事实块去重用。

    全是本地内存读，不调模型也不查库，放在发话路径上代价可以忽略。
    """
    out = []
    try:
        import knowledge_base as _kbc
        for t in _kbc.load():
            # 隔离条目本来就不该参与任何判断，连「别重复讲这个」都不算
            if not _kbc.is_active(t):
                continue
            s_ = " ".join([str(t.get("key") or ""), str(t.get("title") or ""),
                           str(t.get("summary") or "")])
            if s_.strip():
                out.append(s_)
    except Exception:
        pass
    try:
        import persona_growth as _pgc
        d = _pgc.load()
        for k in ("facts", "experiences", "likes", "dislikes"):
            for x in (d.get(k) or []):
                if str(x or "").strip():
                    out.append(str(x))
    except Exception:
        pass
    return out


async def _member_llm(prompt):
    """成员档案提炼用的一次轻量调用。"""
    from . import generation as qq_generation

    return await qq_generation.call_openclaw(
        [{"role": "user", "content": prompt}],
        max_tokens=400, timeout=90, chat_fast=True, internal=True
    )


async def whisper_photo_worker():
    """把面板/悄悄话发进来的图看完，写成看图笔记。

    走后台而不是发话路径：一次视觉调用几秒到几十秒，
    卡在回复前面就是把她晾在 2.5 秒预算外。
    """
    from . import autonomy as qq_autonomy

    await asyncio.sleep(45)
    while True:
        try:
            import whisper as _wph
            import vision_notes as _vn
            recs = await asyncio.to_thread(_wph.pending_images)
            for rec in (recs or []):
                path = str(rec.get("path") or "")
                stored = _vn.note_for(path, scene="private", session="whisper") if path else None
                if path and not stored:
                    await qq_vision._describe_image("", str(rec.get("caption") or ""),
                                          image_ref=path, sensitive=True, session="whisper")
                    stored = _vn.note_for(path, scene="private", session="whisper")
                status = await asyncio.to_thread(_wph.note_done, rec.get("id"),
                                                 qq_autonomy.vision_note_key(path) if stored else "")
                print("[悄悄话图] outcome=%s" % status, flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("[悄悄话图] 异常 " + type(e).__name__ + ": " + str(e)[:70], flush=True)
        await asyncio.sleep(int(os.getenv("WHISPER_PHOTO_POLL_SECONDS", "120")))
