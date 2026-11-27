# -*- coding: utf-8 -*-
"""Independent Web/PWA Direct-Chat request processor extracted from qq_openclaw_bridge."""
import asyncio
import os
import re
import time

import reply_delivery


async def process_requests(deps: dict) -> None:
    """Process queued Web/PWA Direct-Chat messages via unified reply & delivery pipeline."""
    import ceylan_control_runtime
    import direct_chat
    import media_upload
    import sticker_store

    reqs = direct_chat.take_pending(limit=3)
    if not reqs:
        return

    master_ids = sorted(deps.get("master_qq_ids") or ())
    admin_ids = sorted(deps.get("admin_qq_ids") or ())
    master_uid = (
        (master_ids[0] if master_ids else "")
        or os.getenv("DIRECT_CHAT_MASTER_QQ", "").strip()
        or (admin_ids[0] if admin_ids else "")
    )
    user_key = ("private-user-" + str(master_uid)) if master_uid else "direct-master"
    master_name = deps.get("master_display_name") or "主人"

    for req in reqs:
        req_id = str(req.get("id") or "")
        msg_id = str(req.get("msg_id") or "")
        text = str(req.get("text") or "").strip()
        marks = list(req.get("images") or [])
        t0 = time.monotonic()
        try:
            img_refs = []
            for mark in marks:
                abs_path = media_upload.resolve(mark)
                if abs_path:
                    ref = await deps["image_url_to_openai_ref"](abs_path)
                    if ref:
                        img_refs.append(ref)

            if img_refs and master_uid:
                try:
                    deps["remember_private_images"](master_uid, img_refs)
                except Exception:
                    pass

            input_eid = None
            if master_uid:
                syn_event = {
                    "user_id": master_uid,
                    "self_id": os.getenv("BOT_QQ_UID", ""),
                    "message_id": msg_id or req_id,
                    "time": time.time(),
                    "raw_message": text,
                    "message": ([{"type": "text", "data": {"text": text}}] if text else []),
                }
                input_eid = deps["record_private_observation"](syn_event)
                if text:
                    try:
                        import affection as _af_dc
                        _af_dc.set_nick(master_uid, master_name)
                        _af_dc.judge_and_bump(
                            master_uid, text, turn_id=deps["affection_turn"](None, master_uid)
                        )
                    except Exception:
                        pass

            turn_versions = deps["turn_versions"]
            turn_versions[user_key] = turn_versions.get(user_key, 0) + 1
            dc_ver = turn_versions[user_key]
            turn_ctx = deps["turn_context"]
            turn_tok = turn_ctx.set({
                "input_event_ids": ([input_eid] if input_eid else []),
                "version": dc_ver,
                "channel": "direct_chat",
                "direct_msg_id": msg_id or req_id,
            })

            context_note = (
                "这是主人通过独立专属直连通道（Web/PWA）直接发来的消息（完全不经过 QQ）。"
                "请像日常私聊那样自然回答，保持完整人格、记忆与口吻，不要把内部指令说出口。"
            )
            prompt_text = text or "看看这张图"
            try:
                raw_ans = await deps["ask_openclaw"](
                    user_key,
                    prompt_text,
                    group_id=None,
                    image_urls=img_refs or None,
                    context_note=context_note,
                    speaker_id=master_uid or None,
                    speaker_nick=master_name,
                )
            finally:
                turn_ctx.reset(turn_tok)

            sticker_wish = deps["sticker_wish"]
            flirt_burst = deps["flirt_burst"]
            pending_deliveries = deps["pending_deliveries"]
            wish = sticker_wish.pop(user_key, False)
            burst = flirt_burst.pop(user_key, None)
            profile = str((pending_deliveries.get(user_key) or {}).get("reply_profile") or "chat")

            sids = []
            wish_want = str(wish) if (wish and wish is not True) else ""
            if wish:
                rec_w = sticker_store.pick_by_sid(wish_want) if wish_want else None
                if rec_w is None:
                    rec_w = sticker_store.pick_random()
                if rec_w and rec_w.get("id"):
                    sid_w = str(rec_w.get("id"))
                    if sid_w not in sids:
                        sids.append(sid_w)

            cleaned = str(raw_ans or "")
            had_sticker = bool(re.search(r"[\[【]{1,2}\s*斗图", cleaned))
            cleaned, want = deps["parse_sticker_marker"](cleaned)
            if had_sticker or want:
                rec = sticker_store.pick_by_sid(want) if want else None
                if rec is None:
                    rec = sticker_store.pick_random()
                if rec and rec.get("id"):
                    sid_m = str(rec.get("id"))
                    if sid_m not in sids:
                        sids.append(sid_m)

            prepped = reply_delivery.prepare_outbound_text(
                cleaned,
                channel="direct_chat",
                reply_profile=profile,
                report=True,
            )
            clean_text = prepped["text"] if prepped["ok"] else ""
            burst_lines = (
                (burst.get("lines") or [])
                if burst and (time.time() - float(burst.get("ts", 0))) < 180
                else None
            )
            bubbles = reply_delivery.split_direct_bubbles(
                clean_text,
                burst_lines=burst_lines,
                split_fn=ceylan_control_runtime.split_bubbles,
                has_stickers=bool(sids),
            )

            elapsed_ms = int((time.monotonic() - t0) * 1000)
            direct_chat.complete_reply(req_id, bubbles, stickers=sids, elapsed_ms=elapsed_ms, msg_id=msg_id)
            try:
                full_reply = "\n".join(bubbles)
                if full_reply:
                    deps["record_delivered"](user_key, full_reply)
            except Exception as rec_e:
                print("[直连通道] 送达记账失败 " + type(rec_e).__name__, flush=True)
            pending_deliveries.pop(user_key, None)
            try:
                deps["save_histories"]()
            except Exception:
                pass
            print("[直连通道] 已回复 %d 条气泡 (%d ms)" % (len(bubbles), elapsed_ms), flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            deps["pending_deliveries"].pop(user_key, None)
            deps["sticker_wish"].pop(user_key, None)
            deps["flirt_burst"].pop(user_key, None)
            print("[直连通道] 处理失败 " + type(exc).__name__ + ": " + str(exc)[:100], flush=True)
            direct_chat.fail_reply(req_id, type(exc).__name__, msg_id=msg_id)
