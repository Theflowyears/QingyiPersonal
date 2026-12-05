"""Independent Web/PWA Direct-Chat persistence & worker queue.

Runs inside the bot's local data directory, completely decoupled from QQ/OneBot
availability so the owner always has an always-online encrypted channel to Qingyi.
"""
from contextlib import contextmanager
import asyncio
import hashlib
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path

try:
    import safe_store
except ImportError:
    from bot import safe_store

_LOCK = threading.Lock()
MESSAGE_LIMIT = 500
HEARTBEAT_TTL_SECONDS = 25.0
IN_FLIGHT_TIMEOUT_SECONDS = float(os.getenv("DIRECT_CHAT_INFLIGHT_TIMEOUT", "180"))
MAX_CRASH_RETRIES = 2


def _process_identity(pid):
    if os.name != "posix" or not Path("/proc/self/stat").is_file():
        return None
    try:
        fields = Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()
        return "dead" if fields[0] == "Z" else fields[19]
    except (FileNotFoundError, ProcessLookupError):
        return "dead"
    except (OSError, ValueError, IndexError):
        return None


def _expired_recovery(data, item, now):
    from reply_recovery import LIMIT_SECONDS

    if now > float(item.get("ts") or 0) + LIMIT_SECONDS:
        return "expired"
    found = False
    for message in data.get("messages") or []:
        if message.get("role") != "user":
            continue
        if found:
            return "superseded"
        found = message.get("id") == item.get("msg_id")
    return "" if found else "superseded"


def _mark_request(data, item, status):
    for message in data.get("messages") or []:
        if message.get("id") == item.get("msg_id"):
            message["status"] = status
            break


def _matching_claim(data, req_id, claim):
    return next((item for item in data["in_flight"]
                 if item.get("id") == req_id and item.get("claim") == claim), None)


def mark_recoverable(req_id, claim):
    with _tx():
        data = _load_unlocked()
        item = _matching_claim(data, req_id, claim)
        if item is None or item.get("recovering"):
            return False
        item["recoverable"] = True
        return _save_unlocked(data)


def defer_recovery(req_id, claim):
    with _tx():
        data = _load_unlocked()
        item = _matching_claim(data, req_id, claim)
        if item is None or item.get("recovering"):
            return False
        status = _expired_recovery(data, item, time.time())
        _drop_in_flight(data, req_id, item.get("msg_id"))
        if not status:
            data["pending"].append({**item, "recovering": True})
        _mark_request(data, item, status or "recovering")
        return _save_unlocked(data)


def finish_recovery(req_id, claim, status="unavailable"):
    with _tx():
        data = _load_unlocked()
        item = _matching_claim(data, req_id, claim)
        if item is None:
            return False
        _drop_in_flight(data, req_id, item.get("msg_id"))
        _mark_request(data, item, _expired_recovery(data, item, time.time()) or status)
        return _save_unlocked(data)


def _state_file():
    root = os.getenv("DATA_DIR", "./data")
    return os.path.join(root, "direct_chat", "state.json")


def _wake_file():
    scope = os.path.normcase(os.path.realpath(_state_file()))
    key = hashlib.sha256(os.fsencode(scope)).hexdigest()[:32]
    return os.path.join(tempfile.gettempdir(), f"dshchat-direct-{key}.json")


def _notify_worker():
    try:
        with open(_wake_file(), encoding="utf-8") as handle:
            address = json.loads(handle.read(256))
        port, token = address["port"], address["token"]
        if type(port) is not int or not 0 < port < 65536 or not isinstance(token, str) or len(token) != 32:
            return
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as channel:
            channel.setblocking(False)
            channel.sendto(token.encode("ascii"), ("127.0.0.1", port))
    except (OSError, KeyError, TypeError, ValueError):
        # A vanished, stale or unavailable worker is handled by polling.
        pass


class _WakeReceiver(asyncio.DatagramProtocol):
    def __init__(self):
        self.event = asyncio.Event()
        self.token = secrets.token_hex(16)

    def datagram_received(self, packet, _address):
        if secrets.compare_digest(packet, self.token.encode("ascii")):
            self.event.set()


async def run_worker(process_requests, *, poll_interval=0.45):
    """Wake on committed arrivals, with polling for recovery and liveness."""
    receiver = _WakeReceiver()
    transport = None
    try:
        try:
            transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: receiver, local_addr=("127.0.0.1", 0)
            )
            address = {"port": transport.get_extra_info("sockname")[1], "token": receiver.token}
            if not safe_store.atomic_write_json(_wake_file(), address, mode=0o600):
                transport.close()
                transport = None
        except (OSError, NotImplementedError) as exc:
            print("[直连通道] 唤醒不可用，继续轮询 " + type(exc).__name__, flush=True)
        while True:
            receiver.event.clear()
            try:
                touch_heartbeat(min_interval=5.0)
                if await process_requests():
                    continue
            except Exception as exc:
                print("[直连通道] 循环异常 " + type(exc).__name__, flush=True)
            try:
                await asyncio.wait_for(receiver.event.wait(), timeout=poll_interval)
            except asyncio.TimeoutError:
                pass
    finally:
        if transport is not None:
            transport.close()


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


def snapshot(limit=80, after_id="", *, delta=False):
    """Return recent direct-chat messages, pending count, and brain liveness."""
    with _LOCK:
        data = _load_unlocked()
    now = time.time()
    for queue in ("pending", "in_flight"):
        active = []
        for item in data[queue]:
            if not isinstance(item, dict):
                continue
            status = (_expired_recovery(data, item, now)
                      if item.get("recoverable") or item.get("recovering") else "")
            if status and (item.get("recovering") or status == "expired"):
                _mark_request(data, item, status)
            else:
                active.append(item)
        data[queue] = active
    msgs = list(data.get("messages") or [])
    limit = max(1, min(MESSAGE_LIMIT, int(limit or 80)))
    sync = {}
    if delta:
        recent = msgs[-limit:]
        ids = [str(m.get("id") or "") for m in recent]
        reset = not after_id or after_id not in ids
        sync = {"reset": reset, "cursor": ids[-1] if ids else "", "updates": []}
        msgs = recent if reset else recent[ids.index(after_id) + 1:]
        if not reset:
            sync["updates"] = [{key: m[key] for key in ("id", "status", "elapsed_ms", "error", "transcript") if key in m}
                               for m in recent if m.get("role") == "user"]
    elif after_id:
        idx = -1
        for i, m in enumerate(msgs):
            if str(m.get("id") or "") == str(after_id):
                idx = i
                break
        if idx >= 0:
            msgs = msgs[idx + 1:]
    msgs = msgs[-limit:]
    hb = float(data.get("heartbeat_ts") or 0.0)
    age = max(0.0, now - hb) if hb > 0 else None
    pending_count = len(data.get("pending") or [])
    in_flight_count = len(data.get("in_flight") or [])
    if in_flight_count or any(m.get("role") == "user" and m.get("status") == "processing" for m in (data.get("messages") or [])):
        processing = True
    else:
        processing = pending_count > 0
    return {
        **sync,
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
        if not _save_unlocked(data):
            raise OSError("direct chat queue write failed")
    _notify_worker()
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
    from reply_recovery import LIMIT_SECONDS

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
        owner = item.get("owner_identity")
        current_owner = _process_identity(item["owner_pid"]) if owner and item.get("owner_pid") else None
        dead = current_owner is not None and current_owner != owner
        recoverable = item.get("recoverable") or item.get("recovering")
        expired = recoverable and cur > float(item.get("ts") or 0) + LIMIT_SECONDS
        if not dead and not expired and (claimed_at <= 0.0 or (cur - claimed_at) < timeout):
            still_active.append(item)
            continue
        changed = True
        if recoverable:
            status = _expired_recovery(data, item, cur)
            if status or item.get("recovering"):
                _mark_request(data, item, status or "unavailable")
            else:
                requeued.append({**item, "recovering": True})
                _mark_request(data, item, "recovering")
            continue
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
        now = time.time()
        reqs, waiting = [], []
        for item in sorted(data["pending"], key=lambda entry: bool(entry.get("recovering"))):
            if item.get("recovering"):
                status = _expired_recovery(data, item, now)
                if status:
                    _mark_request(data, item, status)
                    changed = True
                    continue
                if now < float(item.get("ts") or 0) + 3.0:
                    waiting.append(item)
                    continue
            (reqs if len(reqs) < max(1, int(limit or 1)) else waiting).append(item)
        data["pending"] = waiting
        if not reqs:
            if changed:
                _save_unlocked(data)
            return []
        claimed_ids = {str(r.get("msg_id") or "") for r in reqs}
        inflight = list(data.get("in_flight") or [])
        seen_req = {str(x.get("id") or "") for x in inflight if isinstance(x, dict)}
        owner = _process_identity(os.getpid())
        claimed = []
        for r in reqs:
            entry = dict(r)
            entry["claimed_at"] = now
            entry["claim"] = secrets.token_hex(12)
            entry["owner_pid"] = os.getpid()
            entry["owner_identity"] = owner
            entry["retries"] = int(entry.get("retries") or 0)
            if str(entry.get("id") or "") not in seen_req:
                inflight.append(entry)
                claimed.append(entry)
        data["in_flight"] = inflight
        for m in data.get("messages") or []:
            if str(m.get("id") or "") in claimed_ids:
                m["status"] = "processing"
        return claimed if _save_unlocked(data) else []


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


def complete_reply(req_id, reply_bubbles, stickers=None, elapsed_ms=0, msg_id="", *, degraded=False, claim=None):
    """Persist assistant reply bubble(s) + optional stickers and mark the user turn done."""
    texts = [str(b or "").strip() for b in (reply_bubbles or []) if str(b or "").strip()]
    bubbles = [text[offset:offset + 1500] for text in texts for offset in range(0, len(text), 1500)]
    sids = [str(s or "").strip()[:64] for s in (stickers or []) if str(s or "").strip()][:3]
    degraded = degraded or not bubbles
    if not bubbles and not sids:
        bubbles = ["（唔，刚才走神了，再跟我说一遍好不好？）"]
    now = time.time()
    added = []
    with _tx():
        data = _load_unlocked()
        if claim is not None:
            item = _matching_claim(data, req_id, claim)
            if item is None:
                return []
            status = (_expired_recovery(data, item, time.time())
                      if item.get("recoverable") or item.get("recovering") else "")
            if status and (item.get("recovering") or status == "expired"):
                _drop_in_flight(data, req_id, msg_id)
                _mark_request(data, item, status)
                _save_unlocked(data)
                return []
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
                "reply_part": idx + 1,
                "reply_parts": len(bubbles),
                "delivery_status": "degraded" if degraded else "committed",
                "elapsed_ms": int(elapsed_ms or 0) if idx == 0 else 0,
            }
            data["messages"].append(item)
            added.append(item)
        data["messages"] = data["messages"][-MESSAGE_LIMIT:]
        data["heartbeat_ts"] = now
        return added if _save_unlocked(data) else []


def fail_reply(req_id, error_text, msg_id="", *, claim=None):
    """Mark a pending request as failed so UI never hangs in typing state."""
    import reply_policy
    now = time.time()
    err = str(error_text or "处理失败").strip()[:300]
    with _tx():
        data = _load_unlocked()
        if claim is not None and _matching_claim(data, req_id, claim) is None:
            return False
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
        return _save_unlocked(data)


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
