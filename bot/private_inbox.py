"""Coalesce private messages and run each conversation in order."""
import asyncio
import time

import reply_latency

_QUIET_SECONDS = 0.6
_MAX_BATCH_WAIT = 1.8


async def _wait_for_batch(inbox):
    deadline = time.monotonic() + _MAX_BATCH_WAIT
    while True:
        version = inbox["version"]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        await asyncio.sleep(min(_QUIET_SECONDS, remaining))
        if version == inbox["version"]:
            return


async def enqueue(inboxes, uid, ws, event, handle):
    box = inboxes.setdefault(uid, {"events": [], "version": 0, "task": None, "ws": ws,
                                 "unanswered": "", "unanswered_ids": [], "unanswered_at": None})
    box["ws"] = ws
    box["events"].append(event)
    box["version"] += 1
    async def drain():
        try:
            while box["events"]:
                await _wait_for_batch(box)
                batch, box["events"] = box["events"], []
                combined = dict(batch[-1])
                combined['_observations_recorded'] = True
                combined["message"] = []
                combined["_unanswered_text"] = box["unanswered"]
                event_ids = [ev["_input_event_id"] for ev in batch if ev.get("_input_event_id")]
                combined["_input_event_ids"] = list(dict.fromkeys(
                    box["unanswered_ids"] + event_ids))[-12:]
                ingress = box["unanswered_at"]
                if ingress is None:
                    ingress = batch[0].get("_ingress_mono")
                box["unanswered"] = ""
                box["unanswered_ids"] = []
                box["unanswered_at"] = None
                for ev in batch:
                    parts = ev.get("message") or ev.get("raw_message") or []
                    if isinstance(parts, str):
                        parts = [{"type": "text", "data": {"text": parts}}]
                    if combined["message"]:
                        combined["message"].append({"type": "text", "data": {"text": "\n"}})
                    combined["message"].extend(parts)
                try:
                    with reply_latency.track("private:" + uid, ingress):
                        unanswered = await handle(box["ws"], combined)
                    if unanswered and box["events"]:
                        box["unanswered"] = unanswered
                        box["unanswered_ids"] = combined["_input_event_ids"]
                        box["unanswered_at"] = ingress
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print("[私聊队列] 本轮处理失败 " + type(exc).__name__ + ": " + str(exc)[:100], flush=True)
                    continue
        finally:
            if inboxes.get(uid) is box:
                inboxes.pop(uid, None)
    if box["task"] is None or box["task"].done():
        box["task"] = asyncio.create_task(drain())
    try:
        await asyncio.shield(box["task"])
    except asyncio.CancelledError:
        box["task"].cancel()
        await asyncio.gather(box["task"], return_exceptions=True)
        raise
