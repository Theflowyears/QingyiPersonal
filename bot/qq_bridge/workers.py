"""Whisper, wishes, life and operations worker entry points."""

import asyncio
import reply_policy
from reply_text import _is_silence
from . import delivery as qq_delivery
from . import generation as qq_generation
from . import prompting as qq_prompting
from . import settings as qq_settings


# ===== 悄悄话通道：控制台里的父子对话 =====
async def process_whisper_requests():
    """把控制台里主人说的话，交给完整的她来回答。"""
    import whisper

    reqs = await asyncio.to_thread(whisper.pending_requests)
    for req in reqs:
        kind = req.get("kind")
        text = str(req.get("text") or "").strip()
        if not text or kind not in ("wish", "chat") or (kind == "wish" and not req["wish_text"]):
            await asyncio.to_thread(whisper.finish_request, req["id"], terminal=True)
            continue
        key = "whisper"
        note = "这是控制台里的私下对话。沿着眼前这条消息回应，语气自然。"
        if kind == "wish":
            key = "wish-" + str(req["wish_id"])
            note += "\n正在回复的愿望：「" + req["wish_text"] + "」。以这条愿望和当前留言为准。"
        try:
            ans = await asyncio.wait_for(qq_generation.ask_openclaw(
                key, text, group_id=None, context_note=note,
                speaker_id=next(iter(qq_settings.MASTER_QQ_IDS), "")), 45)
        except Exception as exc:
            print("[悄悄话] 生成失败 " + type(exc).__name__, flush=True)
            ans = ""
        if _is_silence(ans) or reply_policy.is_degraded_reply(ans):
            ans = ""
        else:
            from self_correct import audit
            ans, _ = audit(ans)
        result = await asyncio.to_thread(whisper.finish_request, req["id"], ans)
        if result == "replied":
            qq_delivery._record_delivered(key, ans)
            if kind == "chat":
                qq_prompting._food_record(ans)
        print("[悄悄话] kind=%s outcome=%s" % (kind, result), flush=True)
        if result == "retry":
            break


async def whisper_worker():
    """检查待回复留言，空闲检查不占用事件循环。"""
    import asyncio
    while True:
        try:
            await process_whisper_requests()
        except Exception as e:
            print("[悄悄话] 循环异常 " + type(e).__name__, flush=True)
        await asyncio.sleep(0.8)


async def wish_archive_worker():
    """每 5 分钟归档一次：了却的愿望收起来，同时写进她的记忆。"""
    import asyncio
    import whisper

    await asyncio.sleep(120)
    while True:
        try:
            done = whisper.archive_finished()
            if done:
                try:
                    import persona_growth
                    for line in done[:6]:
                        persona_growth.record_fact(line)
                        # 别截断：宁可长一点，也不要留半截话
                        persona_growth.record_experience("关于愿望：" + line)
                except Exception as e:
                    print("[愿望墙] 写记忆失败 " + type(e).__name__, flush=True)
                print("[愿望墙] 归档 %d 条并写入记忆" % len(done), flush=True)
        except Exception as e:
            print("[愿望墙] 归档异常 " + type(e).__name__ + ": " + str(e)[:70], flush=True)
        await asyncio.sleep(300)


async def wish_seed_worker():
    """定期让她自己往愿望墙上写点东西。"""
    import asyncio
    import json as _json
    import whisper

    await asyncio.sleep(300)
    while True:
        try:
            if len(whisper.open_wishes()) < 3:
                recent = whisper.build_block(max_chars=600)
                # 把【历史愿望】也给她看，光看开放中的那几条根本发现不了重复。
                try:
                    _hist = [str(w.get("text") or "")[:40]
                             for w in (whisper._load().get("wishes") or [])[-12:]]
                except Exception:
                    _hist = []
                _hist_txt = ("\n".join("- " + x for x in _hist if x)
                             if _hist else "（还没有）")

                prompt = (
                    "你还记得愿望墙吗？那是只属于你和主人的地方，群友看不见。\n"
                    "写 1 到 2 条**新的**愿望。要求：\n"
                    "1. **不许和下面「你已经写过的」重复**，也别换个说法写同一件事。\n"
                    "2. 别老是「换头像」「想知道主人怕什么」「多陪陪我」这几样——已经写过很多次了。\n"
                    "3. 主人是**大三学生**，还在上学。不要提上下班、公司、加班、通勤。\n"
                    "\n可以往这些方向想（挑你自己真的感兴趣的，不要全用）：\n"
                    "- **想去搜一搜**：群里刚聊到的东西、一个没听过的梗、一个你不懂的名词，\n"
                    "  写「想查一下XX是什么意思」「想去看看XX到底是什么」——主人会给你联网。\n"
                    "- **想要更多能力**：能看得懂图片、能自己上网逛、能刷B站看视频、\n"
                    "  能多几句回复的字数、能记住更久之前的事——这些主人都能给你调。\n"
                    "- 想要具体的东西：一本书、一张明信片、一个发夹、一段视频\n"
                    "- 想知道主人这个人的事：她大三在学什么、室友是什么样的人、\n"
                    "  她小时候什么样（**不要问工作**）\n"
                    "- 想做一件事：让她讲个冷笑话、陪你熬一次夜、教你打某个游戏\n"
                    "写完像在跟主人认真提要求，别客气，别怕麻烦。\n"
                    "如果确实没什么新的想要的，才返回空数组。\n\n"
                    "只输出 JSON：\n"
                    '{"wishes": [{"kind": "want 或 know", "text": "一句话"}]}\n\n'
                    "【你已经写过的（不要重复）】\n" + _hist_txt + "\n\n"
                    "【现在还没答的】\n" + (recent or "（空的）") + "\n"
                )

                raw = await qq_generation.call_openclaw(
                    [{"role": "user", "content": prompt}],
                    max_tokens=300, timeout=90, chat_fast=True,
                )
                txt = str(raw or "").strip()
                a = txt.find("{")
                b = txt.rfind("}")
                got = {}
                if a >= 0 and b > a:
                    try:
                        got = _json.loads(txt[a:b + 1])
                    except Exception:
                        got = {}
                added = 0
                for it in (got.get("wishes") or [])[:2]:
                    if not isinstance(it, dict):
                        continue
                    t = str(it.get("text") or "").strip()
                    if len(t) < 2:
                        continue
                    # 以前只判「完全一模一样」，改个说法就能绕过，所以满墙都是换头像。
                    # 这里做粗粒度相似：去掉标点后比较前 12 字，重复率高的直接丢。
                    def _norm(x):
                        return "".join(ch for ch in str(x or "") if ch not in "，。！？、；： 	")
                    _tn = _norm(t)[:12]
                    _dup = False
                    for _w in whisper._load().get("wishes") or []:
                        _wn = _norm(_w.get("text"))[:12]
                        if _tn and _wn and (_tn == _wn or _tn in _wn or _wn in _tn):
                            _dup = True
                            break
                    if _dup:
                        print("[愿望墙] 重复跳过: " + t[:30], flush=True)
                        continue
                    whisper.add_wish(t, it.get("kind") or "want")
                    added += 1
                    print("[愿望墙] 她自己写了一条：" + t[:50], flush=True)
                if added:
                    try:
                        import persona_growth
                        persona_growth.record_experience("往愿望墙上写了 %d 条心里话" % added)
                    except Exception:
                        pass
        except Exception as e:
            print("[愿望墙] 生成失败 " + type(e).__name__, flush=True)
        await asyncio.sleep(6 * 3600)


async def life_worker(ws=None):
    """生活线补写（她自己的这一天）。

    纯本地：读时钟、读已有事件、写认知账本；不联网、不占模型槽位，
    所以即使 NapCat 断了也只是暂停，不会污染账本。
    """
    import life_line
    await life_line.life_worker()


async def ops_outbox_worker(ws=None):
    """运维报文投递。独立模块，不走 send_private_msg 的人格加工。"""
    import ops_channel
    await ops_channel.outbox_worker(ws)
