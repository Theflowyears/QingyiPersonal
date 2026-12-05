"""Prepare QQ message payloads and record confirmed outbox transitions."""
import hashlib
import json
import time
import reply_latency
import reply_policy
import uuid

import self_model
from self_correct import audit


def clean_message_params(action, params):
    """Return permitted message segments, or None if there is nothing to deliver."""
    if action not in ("send_group_msg", "send_private_msg"):
        return params
    message = params.get("message")
    if isinstance(message, str):
        text, _ = audit(message)
        return {**params, "message": text} if text.strip() else None
    if not isinstance(message, list):
        return params
    segments = []
    has_content = False
    for segment in message:
        if not isinstance(segment, dict) or segment.get("type") != "text":
            segments.append(segment)
            if isinstance(segment, dict) and segment.get("type") not in ("at", "reply"):
                has_content = True
            continue
        data = segment.get("data") or {}
        text, _ = audit(data.get("text"))
        if text:
            segments.append({**segment, "data": {**data, "text": text}})
            has_content |= bool(text.strip())
    return {**params, "message": segments} if has_content else None


def receipt_status(response):
    if not isinstance(response, dict):
        return "unknown"
    retcode = response.get("retcode")
    status = response.get("status")
    if status == "async" or type(retcode) is int and retcode == 1:
        return "unknown"
    if status == "failed":
        return "failed"
    if type(retcode) is int:
        return "accepted" if retcode == 0 else "failed"
    return "accepted" if retcode is None and status == "ok" else "unknown"


async def submit(send, action, params, scope, evidence, *, action_id="", logical_key=None,
                 part=0, parts=1, delivery_payload=None, bind_operation=False):
    intent = delivery_payload or {'action': action, 'params': params}
    # Evidence identifies the actual turn; payload distinguishes bubbles in that turn.
    # No evidence means no claim of cross-invocation identity.
    identity = json.dumps([evidence or [action_id or uuid.uuid4().hex], intent],
                          ensure_ascii=False, sort_keys=True)
    key = logical_key or hashlib.sha256(identity.encode('utf-8')).hexdigest()
    self_model.prepare_outbox(key, intent, parts=parts)
    if not self_model.claim_outbox(key, part):
        print('[对话投递] duplicate/ambiguous claim blocked ' + key, flush=True)
        return False
    if action_id:
        self_model.mark_action(action_id, 'submitted')
    response = None
    status = 'unknown'
    try:
        options = {}
        if bind_operation:
            operation = json.dumps([key, part], ensure_ascii=True)
            options["operation_key"] = hashlib.sha256(operation.encode("utf-8")).hexdigest()
        response = await send(action, params, **options)
        if response is not None:
            status = receipt_status(response)
    except Exception as exc:
        response = {'exception': type(exc).__name__, 'message': str(exc)[:160]}
        print('[对话投递] exception ' + str(response), flush=True)
    arrived = time.monotonic()
    turn = reply_latency.current()
    if turn and turn.expected and turn.scope == scope:
        segments = params.get("message")
        body = ("".join(str(s.get("data", {}).get("text") or "") for s in segments
                        if isinstance(s, dict) and s.get("type") == "text")
                if isinstance(segments, list) else str(segments or ""))
        outcome = status
        observed = turn.acknowledged_text.setdefault(key, {})
        if status == "accepted":
            observed[part] = body
        if status != "accepted" or len(observed) == parts or part == parts - 1:
            turn.acknowledged_text.pop(key, None)
            if status == "accepted":
                full = "".join(observed.get(i, "") for i in range(parts)).strip()
                if turn.degraded or reply_policy.is_degraded_reply(full):
                    outcome = "degraded"
                elif len(observed) != parts or turn.expected != full:
                    outcome = "unverified_content"
            reply_latency.full_receipt(scope.partition(":")[0], turn.arrival, outcome, now=arrived)
    try:
        self_model.record_outbox_receipt(key, part, status, str(response))
        if action_id and (status != "accepted" or part == parts - 1):
            aggregate = self_model.get_outbox(key)
            states = [row["state"] for row in aggregate["receipts"]]
            terminal = ("accepted" if all(s == "accepted" for s in states) else
                        "unknown" if "unknown" in states or "accepted" in states else "failed")
            self_model.mark_action(action_id, terminal, result=str(aggregate)[:160])
    except Exception as exc:
        # The pre-send claim is durable. A failure writing the receipt must
        # not undo a wire acknowledgement or cause a second send.
        print("[对话投递] 回执记账失败 status=%s error=%s" % (status, type(exc).__name__), flush=True)
    if status == "accepted":
        reply_latency.accepted(scope)
    return status == "accepted"

