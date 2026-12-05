"""QQ admin, task, sticker and drawing commands."""

import asyncio
import ceylan_runtime
import msg_enhance
import os
import random
import re
import style_engine
import time
import uuid
from onebot_message import extract_image_url_from_segment
from project_config import BOT_ALL_NAMES
from . import delivery as qq_delivery
from . import generation as qq_generation
from . import group_activity as qq_group_activity
from . import group_context as qq_group_context
from . import history as qq_history
from . import prompting as qq_prompting
from . import settings as qq_settings
from . import transport as qq_transport
from . import vision as qq_vision


def extract_task_text(text):
    t = text.strip()

    names = "|".join(re.escape(x) for x in BOT_ALL_NAMES if x)
    prefix = rf"^(?:(?:{names})\s*)?" if names else "^"
    patterns = [
        prefix + r"(?:任务|执行任务|agent任务|Agent任务)\s*[:：,，]?\s*(.+)$",
        r"^(?:/任务|#任务)\s*[:：,，]?\s*(.+)$",
    ]

    for pattern in patterns:
        m = re.match(pattern, t)
        if m:
            return m.group(1).strip()

    return ""


def parse_send_asset_command(text):
    t = text.strip()

    names = "|".join(re.escape(x) for x in BOT_ALL_NAMES if x)
    prefix = rf"^(?:(?:{names})\s*)?" if names else "^"
    m = re.match(prefix + r"发图\s*[:：]\s*(.+)$", t)
    if m:
        return "image", m.group(1).strip()

    m = re.match(prefix + r"发文件\s*[:：]\s*(.+)$", t)
    if m:
        return "file", m.group(1).strip()

    return "", ""


@ceylan_runtime.guard(None)
async def run_agent_task(ws, group_id, user_id, task_text, mention=False):
    task_key = f"{group_id}:{user_id}"

    if task_key in qq_history.running_tasks:
        try:
            import canned_lines
            _busy = canned_lines.pick("busy_previous", task_key) or "上一个还没弄完呢，稍等一下下。"
        except Exception:
            _busy = "上一个还没弄完呢，稍等一下下。"
        await qq_delivery.send_group_msg(ws, group_id, user_id, _busy, mention=mention)
        return

    qq_history.running_tasks.add(task_key)

    try:
        await qq_delivery.send_group_msg(
            ws,
            group_id,
            user_id,
            "好嘞，我一步一步来做；事情多的话每轮都报一声。",
            mention=mention,
        )

        # 任务模式产出较长，注入完整小说文风（分书指纹+排版规范+亲笔范例）
        try:
            task_style_block = style_engine.build_style_block(mode="long")
        except Exception as e:
            print(f"[任务模式文风注入失败] {e}", flush=True)
            task_style_block = ""

        messages = [
            {"role": "system", "content": qq_prompting.get_task_system_prompt() + task_style_block},
            {"role": "user", "content": f"复杂任务如下：{task_text}\n请开始执行第一步。"},
        ]

        for step in range(1, qq_settings.MAX_TASK_STEPS + 1):
            try:
                answer = await qq_generation.call_openclaw(messages, max_tokens=1200, timeout=600)
            except Exception as e:
                await qq_delivery.send_group_msg(ws, group_id, user_id, "任务暂时中断，请稍后再试。", mention=False)
                return

            done = "[DONE]" in answer
            cont = "[CONTINUE]" in answer

            clean = answer.replace("[DONE]", "").replace("[CONTINUE]", "").strip()

            if not clean:
                clean = "此轮无可陈之辞。"

            await qq_delivery.send_group_msg(
                ws,
                group_id,
                user_id,
                f"【任务第{step}轮】\n{clean}",
                mention=False,
            )

            if done:
                await qq_delivery.send_group_msg(ws, group_id, user_id, "事毕。", mention=False)
                return

            messages.append({"role": "assistant", "content": answer})
            messages.append({
                "role": "user",
                "content": (
                    "继续执行下一步。"
                    "若任务已经完成，请总结并以 [DONE] 结尾；"
                    "若尚未完成，请继续执行并以 [CONTINUE] 结尾。"
                ),
            })

            if not cont and step >= 2:
                await qq_delivery.send_group_msg(ws, group_id, user_id, "先停在这儿啦，想继续再喊我一声。", mention=False)
                return

            await asyncio.sleep(1)

        await qq_delivery.send_group_msg(
            ws,
            group_id,
            user_id,
            f"连着做了 {qq_settings.MAX_TASK_STEPS} 轮啦，怕吵到群里，先停在这儿；要接着做再喊我一声。",
            mention=False,
        )

    finally:
        qq_history.running_tasks.discard(task_key)


async def handle_admin_commands(ws, event, group_id, user_id, text,
                                at_me=False, this_msg_id=None, quoted_id=None):
    """解析并执行管理型聊天指令。命中则返回 True（已处理），否则 False。

    指令（需 @机器人 或含触发词，管理员另可无@）：
      /收藏 [消息id]        —— 把被引用消息(或指定id/本条)设为群精华
      /取消收藏 [消息id]
      /撤回 [消息id]        —— 撤回机器人自己发的或指定可见消息
      /引用 <内容>          —— 让机器人就着被引用消息回一句（示例性）
    """
    t = (text or "").strip()
    low = t.lower()

    is_admin = user_id in qq_settings.ADMIN_QQ_IDS
    if not (at_me or any(w in t for w in qq_settings.TRIGGER_WORDS) or is_admin):
        # 只有明确 @ 或触发词或管理员才接管指令，避免误吞普通消息
        pass

    # /power —— 体检报告（@她就能问；主人和管理员随时可问）
    if re.search(r"/power|/体检|/状态|/性能", low):
        if str(user_id) in qq_settings.MASTER_QQ_IDS:
            _txt = ""
            try:
                import power_stat
                _txt = power_stat.report()
            except Exception as _pe:
                print("[体检] 失败 " + type(_pe).__name__, flush=True)
                _txt = "我这会儿有点晕，体检报告拿不出来。"
            await qq_delivery.send_group_msg(ws, group_id, user_id, _txt, mention=at_me)
            return True

    def need_target():
        # 目标消息 id：优先显式参数，其次被引用消息，最后本条
        m = re.search(r"(/收藏|/取消收藏|/撤回)\s+(\d+)", t)
        if m:
            return int(m.group(2))
        if quoted_id is not None:
            return quoted_id
        return this_msg_id

    if "/收藏" in low or "设为精华" in t or "加精" in t:
        target = need_target()
        if target is None:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "没找到要收藏的消息呢，用户引用一条再来呐。", mention=at_me)
            return True
        ok = await msg_enhance.set_essence(ws, target, send_lock=qq_history.send_lock)
        await qq_delivery.send_group_msg(
            ws, group_id, user_id,
            "好嘛，这条我收进精华了。" if ok else "收藏没成功……可能我不是群管呐。",
            mention=at_me
        )
        return True

    if "/取消收藏" in low or "取消精华" in t:
        target = need_target()
        if target is None:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "要取消哪条呀，用户引用一下。", mention=at_me)
            return True
        await msg_enhance.unset_essence(ws, target, send_lock=qq_history.send_lock)
        await qq_delivery.send_group_msg(ws, group_id, user_id, "撤下精华了。", mention=at_me)
        return True

    # /称呼 —— 主人亲自指定某人的叫法（引用那人的消息后使用）
    if "/称呼" in low or "/叫他" in low:
        if not is_admin:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "定称呼这活儿，得主人亲自开口。", mention=at_me)
            return True
        m = re.search(r"/称呼\s+(\S+)", t)
        name = m.group(1).strip() if m else ""
        if not name:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "用法：引用那个人的一条消息，然后打 /称呼 名字。", mention=at_me)
            return True
        if quoted_id is None:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "先引用那个人的一条消息，我才知道说的是谁。", mention=at_me)
            return True
        try:
            import napcat_channel
            import member_memory
            resp = await napcat_channel.channel.call("get_msg", {"message_id": int(quoted_id)}, timeout=15.0)
            sender = ((resp or {}).get("data") or {}).get("sender") or {}
            uid = str(sender.get("user_id") or "").strip()
            if uid:
                member_memory.set_call(group_id, uid, name)
                print("[称呼] group=" + str(group_id) + " uid=" + uid + " -> " + name, flush=True)
                await qq_delivery.send_group_msg(ws, group_id, user_id, "记下了，以后叫他「" + name + "」。", mention=at_me)
            else:
                await qq_delivery.send_group_msg(ws, group_id, user_id, "没查到那条消息是谁发的。", mention=at_me)
        except Exception as e:
            print("[称呼] 失败 " + type(e).__name__ + ": " + str(e)[:80], flush=True)
            await qq_delivery.send_group_msg(ws, group_id, user_id, "记不下，出岔子了。", mention=at_me)
        return True
    if "/撤回" in low:
        if not is_admin:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "撤回这种活儿，得用户（管理员）亲自下令。", mention=at_me)
            return True
        target = need_target()
        if target is None:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "没有可撤回的消息 id 呐。", mention=at_me)
            return True
        ok = await msg_enhance.delete_message(ws, target, send_lock=qq_history.send_lock)
        if ok:
            # 撤回类操作回执本身也撤回，保持干净
            print(f"[撤回完成] msg={target}", flush=True)
        else:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "那条撤不动，可能是别人发的或太久了。", mention=at_me)
        return True

    return False


async def _resolve_image_for_save(quoted_id, image_urls, group_id, user_id, is_private):
    """为“收藏表情”定位一张图片并取回 data_url。
    优先：本条自带图 → 被引用消息的图 → 最近缓存的图。走 NapCat get_image 拿 base64。
    """
    import napcat_channel

    # 1) 本条消息自带的图（用户发图同时打了 /收藏表情）
    for u in (image_urls or []):
        du = await napcat_channel.fetch_image_as_dataurl(u)
        if du:
            return du

    # 2) 被引用的那条消息里的图
    if quoted_id is not None:
        resp = await napcat_channel.channel.call("get_msg", {"message_id": int(quoted_id)}, timeout=15.0)
        data = (resp or {}).get("data") or {}
        segs = data.get("message") or []
        if isinstance(segs, list):
            for s in segs:
                if isinstance(s, dict) and s.get("type") == "image":
                    iu = extract_image_url_from_segment(s.get("data") or {})
                    if iu:
                        du = await napcat_channel.fetch_image_as_dataurl(iu)
                        if du:
                            return du

    # 3) 最近该会话缓存的图
    try:
        if is_private:
            # 同样卡时效：太久以前的图不再拿来回答
            _now3 = time.time()
            recent = []
            for _it in list(qq_history.private_image_cache.get(str(user_id), [])):
                _t3 = _it.get("ts_epoch") if isinstance(_it, dict) else None
                if _t3 is not None:
                    try:
                        if _now3 - float(_t3) > qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS:
                            continue
                    except Exception:
                        pass
                recent.append(_it)
        else:
            recent = qq_vision.get_recent_group_image_urls(group_id, user_id=user_id, max_images=3,
                                                max_age_seconds=qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS)
        for u in reversed(recent):
            url = u if isinstance(u, str) else (u.get("url") if isinstance(u, dict) else None)
            if url:
                du = await napcat_channel.fetch_image_as_dataurl(url)
                if du:
                    return du
    except Exception:
        pass
    return ""


async def handle_sticker_command(ws, event, group_id, user_id, text,
                                 at_me=False, this_msg_id=None, quoted_id=None,
                                 image_urls=None, is_private=False):
    """处理斗图表情包指令。命中返回 True。"""
    import sticker_store
    kind, arg = sticker_store.parse_command(text)
    if kind is None:
        return False

    reply_to = {"group": (ws, group_id, user_id), "private": (ws, user_id)}

    async def say(msg):
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, msg)
        else:
            await qq_delivery.send_group_msg(ws, group_id, user_id, msg, mention=at_me)

    if kind == "save":
        du = await _resolve_image_for_save(quoted_id, image_urls, group_id, user_id, is_private)
        if not du:
            await say("没抓到图呀，用户——发张表情包再打 /收藏表情，或者引用一条带图的再来呐。")
            return True
        # 明确说了「收藏这张」就照收，不再拿尺寸门槛挡她 ——
        # 自动收图才需要判定是不是照片，人工指令不需要。
        rec = await sticker_store.save_sticker_from_dataurl(du, tags=arg,
                                                            note="", force=True)
        if rec and rec.get("deduped"):
            await say("这张库里已经有了啦，就当又见过一次。")
            return True
        if rec:
            tagtxt = "、".join(rec["tags"]) if rec["tags"] else "无标签"
            await say(f"收下啦！这张斗图标签：{tagtxt}（库里有 {sticker_store.stats()['count']} 张）")
        else:
            await say("这张存不下……可能太大或格式不对。")
        return True

    if kind == "send":
        # 一个池子：QQ 收藏由 qq_face_sync_worker 搬进库里，这里不再单独往外面找地址。
        # 以前这条优先发 QQ 收藏、自动补发那条优先发本地库，同一句「斗图」
        # 从两套东西里挑，库里的梗图永远排在小黄脸后面。
        rec = sticker_store.pick_random(arg or None)
        if not rec:
            hint = f"‘{arg}’" if arg else "库里"
            await say(f"{hint}没有对应的斗图，用户先 /收藏表情 存几张嘛。")
            return True
        try:
            action = "send_private_msg" if is_private else "send_group_msg"
            key = "user_id" if is_private else "group_id"
            target = int(user_id) if is_private else int(group_id)
            img = {"type": "image", "data": {"file": _napcat_visible(rec["abs"])}}
            payload = {
                "action": action,
                "params": {key: target, "message": [img]},
                "echo": str(uuid.uuid4()),
            }
            if await qq_delivery._submit_media(ws, action, payload['params'],
                                   topic_qq=user_id, label='[表情包]'):
                sticker_store.bump_used(rec["id"])
        except Exception as e:
            print(f"[斗图发送失败] {e}", flush=True)
            await say("发不出去……我尽力了。")
        return True

    if kind == "list":
        st = sticker_store.stats()
        if not st["count"]:
            await say("斗图库还空着呢，用户发图 + /收藏表情 就能喂给我。")
            return True
        lines = [f"共 {st['count']} 张（上限 {st['max']}）"]
        top = sorted(st["tags"].items(), key=lambda x: -x[1])[:12]
        if top:
            lines.append("标签：" + "、".join(f"{t}({c})" for t, c in top))
        await say("\n".join(lines))
        return True

    if kind == "del":
        # delete_sticker 现在返回 dict：文件进回收目录，误删还能捞回来
        got = sticker_store.delete_sticker(arg)
        await say("删掉了，文件在回收目录里还留着。" if got.get("ok")
                  else "没找到这个 id 的表情包。")
        return True

    return False


_MEDIA_HOST = "/opt/napcat/config/media"
_MEDIA_CONT = "/app/napcat/config/media"


def _napcat_visible(path):
    """把宿主机路径换成 NapCat 容器内可读的路径。

    NapCat 跑在 docker 里，看不到 /opt/qqbot 下的文件。
    直接把宿主机绝对路径塞给它是读不到的——消息静默失败，
    而调用方只看返回值，于是日志照样写「已发送」，群里却什么都没有。
    """
    p = str(path or "")
    if not p or not os.path.isfile(p):
        return p
    if os.path.dirname(p) == _MEDIA_HOST:
        return _MEDIA_CONT + "/" + os.path.basename(p)
    try:
        os.makedirs(_MEDIA_HOST, exist_ok=True)
        name = os.path.basename(p)
        dst = os.path.join(_MEDIA_HOST, name)
        if not os.path.isfile(dst):
            import shutil as _sh
            _sh.copyfile(p, dst)
        try:
            olds = sorted(
                (os.path.join(_MEDIA_HOST, x) for x in os.listdir(_MEDIA_HOST)),
                key=lambda x: os.path.getmtime(x))
            for f in olds[:-40]:
                os.remove(f)
        except Exception:
            pass
        return _MEDIA_CONT + "/" + name
    except Exception as e:
        print("[发图] 中转复制失败 " + type(e).__name__, flush=True)
        return p


@ceylan_runtime.guard(None)
async def _send_image_file(ws, path, group_id=None, user_id=None):
    """把本地图片发给群或私聊。

    返回 True 表示 **NapCat 回执确认收下了**，不是「消息发出去了」。
    """
    if qq_settings.QQ_DRY_RUN:
        print("[DRY-RUN 未发图] " + str(path)[:80], flush=True)
        return True
    try:
        send_path = _napcat_visible(path)
        if group_id:
            action = "send_group_msg"
            params = {"group_id": int(group_id),
                      "message": [{"type": "image", "data": {"file": send_path}}]}
        else:
            action = "send_private_msg"
            params = {"user_id": int(user_id),
                      "message": [{"type": "image", "data": {"file": send_path}}]}

        if not await qq_delivery._submit_media(ws, action, params, topic_qq=user_id, label='[图片] 我画的'):
            print('[发图] 未确认接受，不补发、不记已送达', flush=True)
            return False
        print("[发图] NapCat 已确认 %s" % send_path[:60], flush=True)

        if group_id:
            qq_group_context.record_bot_group_message(group_id, "[图片] 我画的")
            qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
        return True
    except Exception as e:
        print("[发图失败] " + type(e).__name__ + ": " + str(e)[:100], flush=True)
        return False


# 被叫停时她怎么认错——撒娇，不辩解
_DRAW_SORRY = (
    "诶？我弄错了？",
    "唔……我眼拙了，对不起嘛。",
    "好好好，我不画了，别生气。",
    "啊……我查岔了，是笨蛋。",
    "呜，我错了，下次不敢了。",
)


async def _maybe_cancel_draw(ws, text, group_id, user_id, is_private, at_me=False):
    """用户在生图期间喊停：终止任务并撒娇认错。返回 True 表示已接管这条消息。"""
    try:
        import draw_flow
    except Exception:
        return False

    key = str(group_id) if group_id else ("p" + str(user_id))
    if not draw_flow.has_pending(key):
        return False
    if not draw_flow.is_negative(text):
        return False
    owner = str((draw_flow.PENDING.get(key) or {}).get('requester') or '')
    if not is_private and str(user_id) != owner and not (
            str(user_id) in qq_settings.MASTER_QQ_IDS or str(user_id) in qq_settings.ADMIN_QQ_IDS):
        print('[绘图] 喊停者不是任务发起人或管理员，不取消', flush=True)
        return False

    subject = draw_flow.mark_cancel(key)
    print("[绘图] 用户喊停：%s（任务=%s）" % (text[:24], subject), flush=True)
    msg = random.choice(_DRAW_SORRY)
    if subject:
        msg = msg + "「%s」那个我不画了。" % str(subject)[:16]
    try:
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, msg)
        else:
            await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=at_me)
    except Exception as e:
        print("[绘图] 认错发送失败 " + type(e).__name__, flush=True)
    return True


async def _draw_and_send(ws, prompt, group_id, user_id, is_private):
    """后台任务：生成并发送，失败用角色口吻说明。"""
    import image_gen
    res = await image_gen.generate(prompt,
        session='private:' + str(user_id) if is_private else 'group:' + str(group_id),
        visibility='private' if is_private else 'group')
    if res.get("ok"):
        ok = await _send_image_file(ws, res.get("path"),
                                    None if is_private else group_id,
                                    user_id if is_private else None)
        if not ok:
            msg = "画是画好了，可我传不上去呐。"
        else:
            print("[绘图] 已发送 " + str(res.get("path")), flush=True)
            return
    else:
        kind = res.get("kind")
        err = str(res.get("error") or "")[:80]
        print("[绘图失败] kind=%s %s" % (kind, err), flush=True)
        if kind == "api" and ("data_inspection" in err.lower() or "敏感" in err or "违规" in err):
            msg = "这个描述我画不了，换一个说法呐。"
        elif kind == "network":
            msg = "我的画笔卡住了，等会儿再试。"
        else:
            msg = "画不出来……我这画笔今天罢工了。"
    try:
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, msg)
        else:
            await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=False)
    except Exception:
        pass


# 画图前查资料的时间预算：最多 20 秒，超了就直接画。
# 原来每张图先让视觉模型写长描述，实测 58.5 秒，用户盯着日志干等。
RESEARCH_TIMEOUT = float(os.getenv("DRAW_RESEARCH_TIMEOUT", "25"))
RESEARCH_BUDGET = float(os.getenv("DRAW_RESEARCH_BUDGET", "25"))


async def _draw_with_research(ws, prompt, group_id, user_id, is_private, at_me=False):
    from drawing_workflow import draw_with_research

    async def say(msg):
        try:
            if is_private:
                await qq_delivery.send_private_msg(ws, user_id, msg)
            else:
                await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=at_me)
        except Exception as e:
            print("[绘图] 发送失败 " + type(e).__name__, flush=True)

    async def send_image(path):
        return await _send_image_file(ws, path, None if is_private else group_id,
                                      user_id if is_private else None)

    await draw_with_research(prompt, group_id, user_id, is_private, say=say, send_image=send_image,
                             budget=RESEARCH_BUDGET, timeout=RESEARCH_TIMEOUT)


async def handle_draw_command(ws, text, group_id, user_id, is_private, at_me=False):
    """命中绘图指令则接管并返回 True。"""
    import image_gen
    if not image_gen.IMAGE_GEN_ENABLED:
        return False
    from tool_intent import request_text
    prompt = image_gen.detect_intent(request_text(text))
    if not prompt:
        return False

    async def say(msg):
        if is_private:
            await qq_delivery.send_private_msg(ws, user_id, msg)
        else:
            await qq_delivery.send_group_msg(ws, group_id, None, msg, mention=at_me)

    # 群聊里只允许 @ / 主人 / 管理员触发，避免群里随便一句话就烧额度
    if not is_private:
        allowed = (at_me or str(user_id) in qq_settings.MASTER_QQ_IDS
                   or str(user_id) in qq_settings.ADMIN_QQ_IDS)
        if not allowed:
            return False

    if prompt == "__ASK__":
        await say("要我画什么呀？说具体点呐。")
        return True

    # 同一个群/同一个人同时只画一张。
    # 之前阿戊连着发两条指令，两个任务并行跑、先后出图，
    # 看起来就像"一次画了两张"，其实是并发。
    try:
        import draw_flow as _df3
        _draw_key = str(group_id) if group_id else ("p" + str(user_id))
        if _df3.has_pending(_draw_key):
            await say("在画了，等这张出来再说。")
            print("[绘图] 已有任务在跑，本次跳过 prompt=%s" % prompt[:40], flush=True)
            return True
    except Exception:
        pass

    print("[绘图请求] user=%s prompt=%s" % (user_id, prompt[:60]), flush=True)
    await say("好，我先去查查长什么样，别催。")
    qq_transport._spawn(_draw_with_research(ws, prompt, group_id, user_id, is_private, at_me))
    return True
