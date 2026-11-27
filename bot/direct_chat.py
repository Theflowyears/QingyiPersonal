"""Independent Web/PWA Direct-Chat persistence & worker queue.

Runs inside the bot's local data directory, completely decoupled from QQ/OneBot
availability so the owner always has an always-online encrypted channel to Qingyi.
"""
import json
import os
import secrets
import threading
import time

_LOCK = threading.Lock()
MESSAGE_LIMIT = 500
HEARTBEAT_TTL_SECONDS = 25.0


def _state_file():
    root = os.getenv("DATA_DIR", "./data")
    return os.path.join(root, "direct_chat", "state.json")


def _empty():
    return {"messages": [], "pending": [], "heartbeat_ts": 0.0}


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
    with _LOCK:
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
    if any(m.get("role") == "user" and m.get("status") == "processing" for m in (data.get("messages") or [])):
        processing = True
    else:
        processing = pending_count > 0
    return {
        "messages": msgs,
        "pending": pending_count,
        "processing": processing,
        "heartbeat_ts": hb,
        "heartbeat_age_sec": round(age, 1) if age is not None else None,
        "brain_online": (age is not None and age <= HEARTBEAT_TTL_SECONDS),
    }


def enqueue_user_message(text="", images=None):
    """Append an owner message and enqueue it for the independent brain worker."""
    clean_text = str(text or "").strip()[:2000]
    clean_images = [str(p).strip()[:200] for p in (images or []) if str(p or "").strip()][:4]
    if not clean_text and not clean_images:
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
    with _LOCK:
        data = _load_unlocked()
        data["messages"].append(msg)
        data["messages"] = data["messages"][-MESSAGE_LIMIT:]
        data["pending"].append(req)
        _save_unlocked(data)
    return {"message": msg, "request_id": req_id}


def take_pending(limit=3):
    """Claim pending requests so they are processed once."""
    with _LOCK:
        data = _load_unlocked()
        reqs = list(data.get("pending") or [])[:max(1, int(limit or 1))]
        if not reqs:
            return []
        data["pending"] = list(data.get("pending") or [])[len(reqs):]
        claimed_ids = {str(r.get("msg_id") or "") for r in reqs}
        for m in data.get("messages") or []:
            if str(m.get("id") or "") in claimed_ids:
                m["status"] = "processing"
        _save_unlocked(data)
        return reqs


def complete_reply(req_id, reply_bubbles, stickers=None, elapsed_ms=0, msg_id=""):
    """Persist assistant reply bubble(s) + optional stickers and mark the user turn done."""
    bubbles = [str(b or "").strip()[:1500] for b in (reply_bubbles or []) if str(b or "").strip()]
    sids = [str(s or "").strip()[:64] for s in (stickers or []) if str(s or "").strip()][:3]
    if not bubbles and not sids:
        bubbles = ["（唔，刚才走神了，再跟我说一遍好不好？）"]
    now = time.time()
    added = []
    with _LOCK:
        data = _load_unlocked()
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
    with _LOCK:
        data = _load_unlocked()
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
    with _LOCK:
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
    with _LOCK:
        data = _load_unlocked()
        data["messages"] = []
        data["pending"] = []
        return _save_unlocked(data)
