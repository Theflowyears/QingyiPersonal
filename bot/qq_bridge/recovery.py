"""QQ delayed reply recovery and delivery."""

import ceylan_runtime
import hashlib
import reply_delivery
from . import delivery as qq_delivery
from . import group_activity as qq_group_activity
from . import group_context as qq_group_context
from . import history as qq_history
from . import transport as qq_transport


def _schedule_qq_recovery(ws, user_key, user_id, message_id, evidence, *, group_id=None,
                          sequence=0, version=0):
    import reply_latency
    import reply_recovery

    turn = reply_latency.current()
    if turn is None or turn.recover is None:
        return False
    pending = qq_delivery._PENDING_DELIVERIES.pop(user_key, {})
    qq_delivery.STICKER_WISH.pop(user_key, None)
    scope = f"group:{group_id}" if group_id is not None else f"private:{user_id}"
    action = "send_group_msg" if group_id is not None else "send_private_msg"
    recipient = group_id if group_id is not None else user_id

    def still_live():
        if qq_delivery._consent_blocks(recipient, action):
            return False
        if group_id is None:
            return qq_delivery._TURN_VERSIONS.get(user_key, 0) == version
        return not ceylan_runtime.blocked(group_id) and reply_recovery.group_topic_live(
            qq_history.group_message_cache.get(str(group_id), ()), message_id, sequence, user_id)

    async def deliver(answer):
        prepared = reply_delivery.prepare_outbound_text(
            answer, channel="group_quote" if group_id is not None else "private",
            reply_profile="chat", dialogue_state=pending.get("dialogue_state"),
            speaker_names=qq_group_context._speaker_names(group_id) if group_id is not None else None,
            recent_human=qq_group_context._recent_human_texts(group_id, user_key),
            already_delivered_fn=lambda text: qq_delivery._already_delivered(user_key, text),
        )
        if not prepared["ok"]:
            return False
        answer = prepared["text"]
        async with ceylan_runtime.conversation_lock("delivery:" + user_key):
            if not reply_recovery.valid_time(turn.arrival) or not still_live():
                return False
            segments = [{"type": "text", "data": {"text": answer}}]
            params = {"user_id": int(user_id), "message": segments}
            if group_id is not None:
                segments.insert(0, {"type": "reply", "data": {"id": str(message_id)}})
                params = {"group_id": int(group_id), "message": segments}
            recovered = reply_latency.current()
            recovered.expected = answer
            logical_key = hashlib.sha256(f"recovery:{scope}:{message_id}".encode()).hexdigest()
            if not await qq_delivery._submit_chat(ws, action, params, logical_key=logical_key, evidence=evidence,
                                      send_before=turn.arrival + reply_recovery.LIMIT_SECONDS):
                return False
            later_pending = qq_delivery._PENDING_DELIVERIES.get(user_key)
            qq_delivery._PENDING_DELIVERIES[user_key] = {**pending, "text": answer, "signal": {}}
            try:
                if group_id is not None:
                    qq_group_context.record_bot_group_message(group_id, answer, target_uid=user_id)
                    qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
                else:
                    qq_delivery._record_delivered(user_key, answer)
            finally:
                if later_pending is None:
                    qq_delivery._PENDING_DELIVERIES.pop(user_key, None)
                else:
                    qq_delivery._PENDING_DELIVERIES[user_key] = later_pending
            return True

    async def recover():
        with reply_latency.track(scope, turn.arrival, trace_id=turn.trace_id) as recovery_timing:
            recovery_timing.route = turn.route
            recovery_timing.recovering = True
            token = qq_delivery._TURN_CONTEXT.set({"seq": sequence, "version": version, "input_event_ids": evidence})
            try:
                status = await reply_recovery.once(turn.arrival, turn.recover, still_live, deliver)
                if not recovery_timing.outcome_logged:
                    reply_latency.full_receipt(scope.partition(":")[0], turn.arrival, status)
            finally:
                qq_delivery._TURN_CONTEXT.reset(token)

    reply_latency.full_receipt(scope.partition(":")[0], turn.arrival, "recovery_pending")
    if message_id is not None:
        qq_transport._spawn(recover())
    return True
