"""QQ voice commands, transcription and voice output."""

import ceylan_runtime
import json
import os
import random
import re
import uuid
from reply_text import scrub_silence
from reply_text import strip_emoji
from tool_intent import _VOICE_ASK
from tool_intent import _VOICE_NOT
from . import delivery as qq_delivery
from . import group_context as qq_group_context
from . import history as qq_history
from . import settings as qq_settings
from . import transport as qq_transport


# ── 语音回应策略：回文字还是回语音，以及值不值得回 ──
VOICE_POLICY_FILE = os.path.join(qq_history.MEMORY_DIR, "voice_policy.json")


def _voice_policy():
    try:
        if os.path.isfile(VOICE_POLICY_FILE):
            with open(VOICE_POLICY_FILE, encoding="utf-8") as f:
                return json.load(f) or {}
    except Exception:
        pass
    return {}


# 无意义识别结果：语气词、噪声、空转写，都不该拿去回复
_MEANINGLESS = re.compile(
    r"^[\s。，、,.!?？！~…\-—]*$"
    r"|^[嗯啊哦呃诶欸唉呀哈嘿哎咦噢喔噢啊]+[。，、,.!?？！~…\s]*$"
    r"|^(谢谢|谢谢观看|谢谢大家|字幕|音乐|掌声|笑声|背景音|无内容|空白)[。，.\s]*$"
    r"|(字幕由|字幕组|请不吝|点赞|订阅|转发)",
)


def _meaningless_text(text):
    """转写出来的是不是没意义的东西。"""
    t = str(text or "").strip()
    if not t:
        return True
    if len(t) <= 1:
        return True
    if _MEANINGLESS.search(t):
        return True
    # 去掉语气词和标点后一个实词都不剩，才算没意义。
    # 注意别把「在吗」「在哪」这种两个字的短问句误杀。
    core = re.sub(r"[嗯啊哦呃诶欸唉呀哈嘿哎咦噢喔、，,。.!?？！~…\s]", "", t)
    return len(core) == 0


def _should_reply_by_voice():
    """这一轮用语音回还是文字回。默认 50/50。"""
    pol = _voice_policy()
    try:
        chance = int(pol.get("voice_reply_chance", 50))
    except Exception:
        chance = 50
    chance = max(0, min(100, chance))
    return random.randint(1, 100) <= chance


@ceylan_runtime.guard(None)
# ── 语音转写：把语音条变成文字，她才知道人家说了啥 ──

async def transcribe_voice_segments(voice_recs, *, session="", visibility="private"):
    """把语音段转成文字。返回一段给人看的文本，失败返回空。"""
    if not voice_recs:
        return ""
    try:
        import asr
    except Exception:
        return ""
    if not asr.configured():
        return ""

    out = []
    for _rc in voice_recs[:2]:
        _p = ""
        _is_temp = False
        try:
            import napcat_channel
            _p, _is_temp = await napcat_channel.fetch_record_file(_rc, timeout=30.0)
        except Exception as _ve:
            print("[语音转写] 取语音失败 " + type(_ve).__name__, flush=True)

        if not _p:
            continue
        try:
            _r = await asr.transcribe_async(_p, session=session, visibility=visibility)
            if isinstance(_r, dict) and _r.get("ok") and _r.get("text"):
                out.append(str(_r["text"]))
        except Exception as _ae:
            print("[语音转写] 识别异常 " + type(_ae).__name__, flush=True)
        finally:
            if _is_temp and _p and os.path.isfile(_p):
                try:
                    os.remove(_p)
                except OSError:
                    pass

    if not out:
        return ""
    _txt = "；".join(out)
    print("[语音转写] -> %s" % _txt[:60], flush=True)
    return _txt


def region_join(transcribed, origin):
    """转写文字与原文字合并：原来是占位符就只留转写。"""
    o = str(origin or "").strip()
    if not o or o in ("[语音]", "语音"):
        return ""
    return " " + o


# ===== 唱歌：点歌 -> 生成歌词 -> TTS -> 发语音 =====
async def _send_voice_file(ws, path, group_id=None, user_id=None):
    """把本地语音发给群或私聊。"""
    from . import group_activity as qq_group_activity

    if qq_settings.QQ_DRY_RUN:
        print("[DRY-RUN 未发语音] " + str(path)[:80], flush=True)
        return True
    try:
        if group_id:
            payload = {"action": "send_group_msg",
                       "params": {"group_id": int(group_id),
                                  "message": [{"type": "record", "data": {"file": path}}]},
                       "echo": str(uuid.uuid4())}
        else:
            payload = {"action": "send_private_msg",
                       "params": {"user_id": int(user_id),
                       "message": [{"type": "record", "data": {"file": path}}]},
                       "echo": str(uuid.uuid4())}
        if not await qq_delivery._submit_chat(ws, payload['action'], payload['params']):
            print('[语音] 未确认接受，不记已发送', flush=True)
            return False
        if group_id:
            qq_group_context.record_bot_group_message(group_id, "[语音]")
            qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
        print("[语音] 已发送", flush=True)
        return True
    except Exception as e:
        print("[发语音失败] " + type(e).__name__ + ": " + str(e)[:100], flush=True)
        return False


async def _lyrics_for(song, voice_name):
    """让模型给出要唱的歌词。"""
    from . import generation as qq_generation

    if song:
        ask = ("用户点了一首歌：《" + song + "》。\n"
               "你要唱这首歌里最经典的 2 到 4 句歌词。\n"
               "只输出歌词本身，不要歌名、不要引号、不要解释。"
               "如果不知道这首歌，就即兴编两句顺口的，别说不认识。")
    else:
        ask = ("用户让你随便唱两句。\n"
               "即兴编 2 到 4 句顺口、押韵、像歌一样的词。\n"
               "只输出歌词本身，不要解释。")
    try:
        ans = await qq_generation.call_openclaw(
            [{"role": "user", "content": ask}],
            max_tokens=160, timeout=60, chat_fast=True
        )
        ans = strip_emoji((ans or "").strip())
        for pre in ("歌词：", "歌词:", "唱："):
            if ans.startswith(pre):
                ans = ans[len(pre):].strip()
        return ans[:qq_settings.TTS_MAX_CHARS]
    except Exception as e:
        print("[歌词生成失败] " + str(e)[:80], flush=True)
        return ""


async def _sing_and_send(ws, song, voice, group_id, user_id, is_private, nick_hint=""):
    """后台：生成歌词 -> 合成 -> 发语音。"""
    import tts
    lyrics = await _lyrics_for(song, voice)
    if not lyrics:
        lyrics = song if song else "我今天心情好，随便哼两句。"
    res = await tts.synth(lyrics, voice=voice, sing=True,
        session='private:' + str(user_id) if is_private else 'group:' + str(group_id),
        visibility='private' if is_private else 'group')
    if res.get("ok"):
        ok = await _send_voice_file(ws, res.get("path"),
                                    None if is_private else group_id,
                                    user_id if is_private else None)
        if ok:
            print("[唱歌] 已发送 " + str(res.get("path")), flush=True)
            return
        msg = "唱是唱了，可我传不上去。"
    else:
        kind = res.get("kind")
        err = str(res.get("error") or "")[:60]
        print("[唱歌失败] kind=%s %s" % (kind, err), flush=True)
        msg = "嗓子今天哑了，唱不出来。" if kind != "network" else "我这嗓子卡住了，等会儿再点。"
    try:
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, msg)
        else:
            await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=False)
    except Exception:
        pass


# ── 语音发言：她"说"出来，不是唱 ──
# 之前只有唱歌有处理路径，"发条语音"会当普通聊天走掉，只回文字。
# 注意：要她的「说话语音」，不是提到「语音」这个词的别的意思。
#   「语音包」是资源包，「语音助手」是App，「语音条码」啥也不是——都不该触发合成。
def _speech_text(answer, limit=80):
    """把一句正常回复变成适合念出来的话。

    不是另写一句，是把已经想好的那句收拾干净：
    去掉方括号表情、markdown、换行和多余的标点，太长就截到第一个句号附近。
    """
    t = scrub_silence(str(answer or "")).strip()
    if not t:
        return ""
    # 方括号表情 / 动作描写
    t = re.sub(r"\[[^\]]{1,8}\]", "", t)
    t = re.sub(r"[（(][^）)]{1,10}[）)]", "", t)
    # markdown 修饰
    t = re.sub(r"[*#`_~>]+", "", t)
    # 换行、连续标点
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"[，,]{2,}", "，", t)
    if not t:
        return ""
    # 太长就在句子边界收住，别念一整段
    if len(t) > limit:
        cut = -1
        for ch in ("。", "！", "？", "…"):
            k = t.rfind(ch, 0, limit + 10)
            if k > cut:
                cut = k
        t = t[:cut + 1] if cut > 8 else t[:limit]
    return t.strip(" ，,、")


async def _voice_and_send(ws, ask_text, group_id, user_id, is_private, at_me=False, hint=""):
    """像平常那样想出一句回复，然后把这句念出来发成语音条。

    关键：和文字回复走同一条链路——同一个会话历史、同一套人设、
    同样的看图/记忆/情绪。不另开「语音专用」提示词，
    否则她会答非所问，说的跟刚才聊的完全对不上。
    """
    from . import generation as qq_generation

    import tts
    try:
        user_key = "group-"+str(group_id) if group_id else "private-user-"+str(user_id)
        # 用和文字回复完全相同的会话 key，别开小号
        # This path is reached for an addressed voice turn or an accepted voice command.
        token = qq_delivery._TURN_CONTEXT.set({**qq_delivery._TURN_CONTEXT.get(), "directed": True})
        try:
            answer = await qq_generation.ask_openclaw(
                user_key, ask_text,
                group_id=group_id,
                context_note=hint,
                speaker_id=user_id,
                speaker_nick="",
            )
        finally:
            qq_delivery._TURN_CONTEXT.reset(token)
        say = _speech_text(answer)
        # 语音也是她的发言：把机制残渣念出来比打字发出去更糟，同样过一道。
        try:
            import self_correct as _scv
            say, _v_hits = _scv.audit(say)
            if _v_hits:
                _scv.record(_v_hits, answer)
                print("[自我纠正] voice=%s 去掉 %s" % (user_id, "、".join(_v_hits)), flush=True)
        except Exception:
            pass
        if not say:
            say = "唔……我没想好说啥。"

        print("[语音发言] 内容=%s" % say[:60], flush=True)
        res = await tts.synth(say, sing=False,
            session='private:' + str(user_id) if is_private else 'group:' + str(group_id),
            visibility='private' if is_private else 'group')
        if not res.get("ok"):
            err = str(res.get("error") or "")[:60]
            print("[语音发言] 合成失败 " + err, flush=True)
            msg = "我嗓子哑了，说不出来……" if res.get("kind") != "disabled" else "语音功能没开呐。"
            try:
                if is_private:
                    await qq_delivery.send_private_msg(ws, user_id, msg)
                else:
                    await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=at_me)
            except Exception:
                pass
            return

        ok = await _send_voice_file(ws, res.get("path"),
                                    None if is_private else group_id,
                                    user_id if is_private else None)
        print("[语音发言] 已发送 %s (%s通道 %.1fs)" % (
            res.get("path"), res.get("provider") or "直连", res.get("seconds") or 0), flush=True)
        if not ok:
            try:
                if is_private:
                    await qq_delivery.send_private_msg(ws, user_id, "语音做好了，可发不出去呐。")
                else:
                    await qq_delivery.send_group_msg(ws, group_id, None, "语音做好了，可发不出去呐。", mention=False)
            except Exception:
                pass
    except Exception as e:
        import traceback as _tb
        print("[语音发言] 异常 " + type(e).__name__ + ": " + str(e)[:100], flush=True)
        _tb.print_exc()


async def handle_voice_command(ws, text, group_id, user_id, is_private, at_me=False):
    """命中"发条语音"这类要求则接管。"""
    import tts
    if not tts.TTS_ENABLED:
        return False
    from tool_intent import request_text
    t = request_text(text)
    if not _VOICE_ASK.search(t):
        return False
    # 提到"语音"这个词，不等于要她开口（语音包/语音助手/语音识别…）
    if _VOICE_NOT.search(t):
        return False
    # 要唱歌的交给唱歌流程
    try:
        if tts.detect_sing(t)[0]:
            return False
    except Exception:
        pass
    if not is_private:
        if not (at_me or str(user_id) in qq_settings.MASTER_QQ_IDS or str(user_id) in qq_settings.ADMIN_QQ_IDS):
            return False
    print("[语音请求] user=%s text=%s" % (user_id, t[:40]), flush=True)

    # 合成要二十来秒，先说一句把人接住
    try:
        _ack = random.choice(("唔……我清下嗓子。", "行，我说给你听。",
                              "让我想想该说啥……", "等着，我张嘴了。"))
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, _ack)
        else:
            await qq_delivery.send_group_msg(ws, group_id, None, _ack, mention=at_me)
    except Exception:
        pass

    # 「发个语音」这类指令没说明要说什么，给个提示让她自己起话头；
    # 注意这只是提示，说的内容还是她正常那一套，不是另编一句台词。
    _hint = ("对方就是想要你说句话，没别的意思。"
             "按你平常那样回他就行——随口一句日常话、打个招呼、吐槽一下自己，"
             "别反问他想听什么，也别解释这是语音。")
    qq_transport._spawn(_voice_and_send(ws, t, group_id, user_id, is_private, at_me, hint=_hint))
    return True


async def handle_sing_command(ws, text, group_id, user_id, is_private, at_me=False):
    """命中点歌意图则接管。"""
    import tts
    if not tts.TTS_ENABLED:
        return False
    from tool_intent import request_text
    sing, song = tts.detect_sing(request_text(text))
    if not sing:
        return False

    async def say(msg):
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, msg)
        else:
            await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=at_me)

    if not is_private:
        allowed = (at_me or str(user_id) in qq_settings.MASTER_QQ_IDS
                   or str(user_id) in qq_settings.ADMIN_QQ_IDS)
        if not allowed:
            return False

    voice = tts.detect_voice(text) or "amiya"
    print("[点歌] user=%s song=%s voice=%s" % (user_id, song or "(即兴)", voice), flush=True)
    await say("好，我这就唱两句。" if not song else ("好，我唱《" + song + "》，等等呐。"))
    qq_transport._spawn(_sing_and_send(ws, song, voice, group_id, user_id, is_private))
    return True
