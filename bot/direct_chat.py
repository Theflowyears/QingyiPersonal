"""Independent Web/PWA Direct-Chat persistence & worker queue.

Runs inside the bot's local data directory, completely decoupled from QQ/OneBot
availability so the owner always has an always-online encrypted channel to Qingyi.
"""
from contextlib import contextmanager
import json
import os
import secrets
import threading
import time

try:
    import safe_store
except ImportError:
    from bot import safe_store

_LOCK = threading.Lock()
MESSAGE_LIMIT = 500
HEARTBEAT_TTL_SECONDS = 25.0
IN_FLIGHT_TIMEOUT_SECONDS = float(os.getenv("DIRECT_CHAT_INFLIGHT_TIMEOUT", "180"))
MAX_CRASH_RETRIES = 2


def _state_file():
    root = os.getenv("DATA_DIR", "./data")
    return os.path.join(root, "direct_chat", "state.json")


@contextmanager
def _tx():
    """Serialize mutations across threads and between Web and Bot subprocesses."""
    path = _state_file()
    with _LOCK:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with safe_store.file_transaction(path):
            yield


def _empty():
    return {"messages": [], "pending": [], "in_flight": [], "heartbeat_ts": 0.0}


def _load_unlocked():
    path = _state_file()
    data = _empty()
    try:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                raw = json.load(f) or {}
            if isinstance(raw, dict):
                if isinstance(raw.get("messages"), list):
                    data["messages"] = raw["messages"][-MESSAGE_LIMIT:]
                if isinstance(raw.get("pending"), list):
                    data["pending"] = raw["pending"]
                if isinstance(raw.get("in_flight"), list):
                    data["in_flight"] = raw["in_flight"]
                try:
                    data["heartbeat_ts"] = float(raw.get("heartbeat_ts") or 0.0)
                except (TypeError, ValueError):
                    data["heartbeat_ts"] = 0.0
    except Exception as exc:
        print("[直连通道] 读取状态失败 " + type(exc).__name__, flush=True)
    return data


def _save_unlocked(data):
    path = _state_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for attempt in range(6):
        tmp = "%s.%d.%d.tmp" % (path, os.getpid(), attempt)
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            return True
        except Exception as exc:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass
            if attempt >= 5:
                print("[直连通道] 保存失败 " + type(exc).__name__, flush=True)
                return False
            time.sleep(0.08 * (attempt + 1))
    return False


def touch_heartbeat(min_interval=5.0):
    """Record worker liveness without excessive disk writes."""
    with _tx():
        data = _load_unlocked()
        now = time.time()
        if (now - float(data.get("heartbeat_ts") or 0.0)) < float(min_interval):
            return False
        data["heartbeat_ts"] = now
        return _save_unlocked(data)


def snapshot(limit=80, after_id=""):
    """Return recent direct-chat messages, pending count, and brain liveness."""
    with _LOCK:
        data = _load_unlocked()
    msgs = list(data.get("messages") or [])
    if after_id:
        idx = -1
        for i, m in enumerate(msgs):
            if str(m.get("id") or "") == str(after_id):
                idx = i
                break
        if idx >= 0:
            msgs = msgs[idx + 1:]
    limit = max(1, min(MESSAGE_LIMIT, int(limit or 80)))
    msgs = msgs[-limit:]
    hb = float(data.get("heartbeat_ts") or 0.0)
    age = max(0.0, time.time() - hb) if hb > 0 else None
    pending_count = len(data.get("pending") or [])
    in_flight_count = len(data.get("in_flight") or [])
    if in_flight_count or any(m.get("role") == "user" and m.get("status") == "processing" for m in (data.get("messages") or [])):
        processing = True
    else:
        processing = pending_count > 0
    return {
        "messages": msgs,
        "pending": pending_count,
        "in_flight": in_flight_count,
        "processing": processing,
        "heartbeat_ts": hb,
        "heartbeat_age_sec": round(age, 1) if age is not None else None,
        "brain_online": (age is not None and age <= HEARTBEAT_TTL_SECONDS),
    }


def enqueue_user_message(text="", images=None, audio="", audio_duration=0.0):
    """Append an owner message and enqueue it for the independent brain worker."""
    clean_text = str(text or "").strip()[:2000]
    clean_images = [str(p).strip()[:200] for p in (images or []) if str(p or "").strip()][:4]
    clean_audio = str(audio or "").strip()[:200]
    try:
        dur = round(max(0.0, min(600.0, float(audio_duration or 0.0))), 1)
    except (TypeError, ValueError):
        dur = 0.0
    if not clean_text and not clean_images and not clean_audio:
        return None
    now = time.time()
    msg_id = "dc_" + secrets.token_hex(6)
    req_id = "req_" + secrets.token_hex(6)
    msg = {
        "id": msg_id,
        "role": "user",
        "text": clean_text,
        "images": clean_images,
        "stickers": [],
        "ts": now,
        "status": "pending",
    }
    req = {
        "id": req_id,
        "msg_id": msg_id,
        "text": clean_text,
        "images": clean_images,
        "ts": now,
    }
    if clean_audio:
        msg["audio"] = clean_audio
        msg["audio_duration"] = dur
        req["audio"] = clean_audio
        req["audio_duration"] = dur
    with _tx():
        data = _load_unlocked()
        data["messages"].append(msg)
        data["messages"] = data["messages"][-MESSAGE_LIMIT:]
        data["pending"].append(req)
        _save_unlocked(data)
    return {"message": msg, "request_id": req_id}


def update_user_transcript(msg_id, transcript):
    """Attach ASR transcript onto an existing direct-chat user message."""
    clean_t = str(transcript or "").strip()[:2000]
    if not msg_id or not clean_t:
        return False
    with _tx():
        data = _load_unlocked()
        changed = False
        for m in data.get("messages") or []:
            if str(m.get("id") or "") == str(msg_id) and m.get("role") == "user":
                m["transcript"] = clean_t
                if not str(m.get("text") or "").strip():
                    m["text"] = clean_t
                changed = True
                break
        if changed:
            return _save_unlocked(data)
    return False


def _recover_stale_in_flight(data, now=None):
    """Re-queue stalled in-flight items after a worker crash, or fail after MAX_CRASH_RETRIES."""
    cur = time.time() if now is None else float(now)
    timeout = max(0.05, float(os.getenv("DIRECT_CHAT_INFLIGHT_TIMEOUT", str(IN_FLIGHT_TIMEOUT_SECONDS))))
    inflight = list(data.get("in_flight") or [])
    if not inflight:
        return False
    still_active = []
    requeued = []
    changed = False
    for item in inflight:
        if not isinstance(item, dict):
            changed = True
            continue
        claimed_at = float(item.get("claimed_at") or item.get("ts") or 0.0)
        if claimed_at <= 0.0 or (cur - claimed_at) < timeout:
            still_active.append(item)
            continue
        changed = True
        retries = int(item.get("retries") or 0) + 1
        msg_id = str(item.get("msg_id") or "")
        if retries > MAX_CRASH_RETRIES:
            for m in data.get("messages") or []:
                if msg_id and str(m.get("id") or "") == msg_id:
                    m["status"] = "error"
                    m["error"] = "worker_crashed"
        else:
            item["retries"] = retries
            item.pop("claimed_at", None)
            requeued.append(item)
            for m in data.get("messages") or []:
                if msg_id and str(m.get("id") or "") == msg_id:
                    m["status"] = "pending"
    if changed:
        data["in_flight"] = still_active
        data["pending"] = requeued + list(data.get("pending") or [])
    return changed


def take_pending(limit=3):
    """Claim pending requests into persisted in_flight storage (requeued on crash/timeout)."""
    with _tx():
        data = _load_unlocked()
        changed = _recover_stale_in_flight(data)
        reqs = list(data.get("pending") or [])[:max(1, int(limit or 1))]
        if not reqs:
            if changed:
                _save_unlocked(data)
            return []
        now = time.time()
        data["pending"] = list(data.get("pending") or [])[len(reqs):]
        claimed_ids = {str(r.get("msg_id") or "") for r in reqs}
        inflight = list(data.get("in_flight") or [])
        seen_req = {str(x.get("id") or "") for x in inflight if isinstance(x, dict)}
        for r in reqs:
            entry = dict(r)
            entry["claimed_at"] = now
            entry["retries"] = int(entry.get("retries") or 0)
            if str(entry.get("id") or "") not in seen_req:
                inflight.append(entry)
        data["in_flight"] = inflight
        for m in data.get("messages") or []:
            if str(m.get("id") or "") in claimed_ids:
                m["status"] = "processing"
        _save_unlocked(data)
        return reqs


def _drop_in_flight(data, req_id, msg_id):
    rid = str(req_id or "")
    mid = str(msg_id or "")
    if not (rid or mid):
        return
    data["in_flight"] = [
        x for x in (data.get("in_flight") or [])
        if isinstance(x, dict)
        and (not rid or str(x.get("id") or "") != rid)
        and (not mid or str(x.get("msg_id") or "") != mid)
    ]


def complete_reply(req_id, reply_bubbles, stickers=None, elapsed_ms=0, msg_id=""):
    """Persist assistant reply bubble(s) + optional stickers and mark the user turn done."""
    bubbles = [str(b or "").strip()[:1500] for b in (reply_bubbles or []) if str(b or "").strip()]
    sids = [str(s or "").strip()[:64] for s in (stickers or []) if str(s or "").strip()][:3]
    if not bubbles and not sids:
        bubbles = ["（唔，刚才走神了，再跟我说一遍好不好？）"]
    now = time.time()
    added = []
    with _tx():
        data = _load_unlocked()
        _drop_in_flight(data, req_id, msg_id)
        for m in data.get("messages") or []:
            if msg_id and str(m.get("id") or "") == str(msg_id):
                m["status"] = "done"
                m["elapsed_ms"] = int(elapsed_ms or 0)
        if not bubbles and sids:
            bubbles = [""]
        for idx, text in enumerate(bubbles):
            item = {
                "id": "dc_" + secrets.token_hex(6),
                "role": "assistant",
                "text": text,
                "images": [],
                "stickers": sids if idx == len(bubbles) - 1 else [],
                "ts": now + idx * 0.01,
                "status": "done",
                "reply_to": str(msg_id or req_id),
                "elapsed_ms": int(elapsed_ms or 0) if idx == 0 else 0,
            }
            data["messages"].append(item)
            added.append(item)
        data["messages"] = data["messages"][-MESSAGE_LIMIT:]
        data["heartbeat_ts"] = now
        _save_unlocked(data)
    return added


def fail_reply(req_id, error_text, msg_id=""):
    """Mark a pending request as failed so UI never hangs in typing state."""
    import reply_policy
    now = time.time()
    err = str(error_text or "处理失败").strip()[:300]
    with _tx():
        data = _load_unlocked()
        _drop_in_flight(data, req_id, msg_id)
        for m in data.get("messages") or []:
            if msg_id and str(m.get("id") or "") == str(msg_id):
                m["status"] = "error"
                m["error"] = err
        data["messages"].append({
            "id": "dc_" + secrets.token_hex(6),
            "role": "assistant",
            "text": reply_policy.recover("direct_error"),
            "images": [],
            "stickers": [],
            "ts": now,
            "status": "error",
            "reply_to": str(msg_id or req_id),
        })
        data["messages"] = data["messages"][-MESSAGE_LIMIT:]
        data["heartbeat_ts"] = now
        _save_unlocked(data)
    return True


def append_assistant_bubbles(reply_bubbles, stickers=None, reply_to="", elapsed_ms=0):
    """Append asynchronous assistant follow-up bubbles into direct-chat history."""
    bubbles = [str(b or "").strip()[:1500] for b in (reply_bubbles or []) if str(b or "").strip()]
    sids = [str(s or "").strip()[:64] for s in (stickers or []) if str(s or "").strip()][:3]
    if not bubbles and not sids:
        return []
    if not bubbles and sids:
        bubbles = [""]
    now = time.time()
    added = []
    with _tx():
        data = _load_unlocked()
        for idx, text in enumerate(bubbles):
            item = {
                "id": "dc_" + secrets.token_hex(6),
                "role": "assistant",
                "text": text,
                "images": [],
                "stickers": sids if idx == len(bubbles) - 1 else [],
                "ts": now + idx * 0.01,
                "status": "done",
                "reply_to": str(reply_to or ""),
                "elapsed_ms": int(elapsed_ms or 0) if idx == 0 else 0,
            }
            data["messages"].append(item)
            added.append(item)
        data["messages"] = data["messages"][-MESSAGE_LIMIT:]
        data["heartbeat_ts"] = now
        _save_unlocked(data)
    return added


def clear_history():
    """Clear direct-chat UI history only (does not delete long-term memory)."""
    with _tx():
        data = _load_unlocked()
        data["messages"] = []
        data["pending"] = []
        data["in_flight"] = []
        return _save_unlocked(data)
