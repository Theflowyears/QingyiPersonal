"""Bounded, content-free traces of the QQ transport we own."""

import json
import os
from pathlib import Path
import re


_LIMIT = 2 * 1024 * 1024
_NAME = re.compile(r"[a-zA-Z0-9_.-]{1,64}")
_KNOWN_SEGMENTS = {"at", "face", "file", "forward", "image", "json", "record", "reply", "text", "video"}
_FIELDS = ("message_id", "group_id", "user_id", "self_id", "sender", "time")


def enabled():
    return os.getenv("QQ_ONEBOT_TRACE", "0").strip() == "1"


def _append(record):
    from safe_store import file_transaction
    path = Path(os.getenv("DATA_DIR", "./data")) / "qq_transport_shapes.ndjson"
    payload = (json.dumps({"schema": 1, **record}, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
    try:
        with file_transaction(path):
            if path.is_file() and path.stat().st_size + len(payload) > _LIMIT:
                os.replace(path, path.with_suffix(".ndjson.previous"))
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "ab") as stream:
                stream.write(payload)
    except OSError as exc:
        print("[QQ 形态采样] 写入失败 " + type(exc).__name__, flush=True)


def message(event, segments):
    if event.get("message_type") not in ("group", "private"):
        return
    types = [seg.get("type") for seg in segments[:128]]
    _append({"kind": "message", "scope": event["message_type"],
             "fields": [field for field in _FIELDS if field in event],
             "segments": [kind if isinstance(kind, str) and kind in _KNOWN_SEGMENTS else "other" for kind in types],
             "format": "cq" if isinstance(event.get("message"), str) else "array"})


def reply(action, response, elapsed):
    if not isinstance(action, str) or not _NAME.fullmatch(action):
        return
    result = response if isinstance(response, dict) else {}
    code = result.get("retcode")
    status = result.get("status")
    _append({"kind": "reply", "action": action, "retcode": code if type(code) is int else None,
             "status": status if status in ("ok", "failed", "async") else None,
             "elapsed_ms": min(300000, max(0, round(elapsed * 1000)))})


def replay(path, normalize):
    """Reconstruct synthetic events from shapes and check the existing message normalizer."""
    counts = {"private": 0, "group": 0, "replies": 0}
    with Path(path).open("rb") as stream:
        size = 0
        while row := stream.readline(16385):
            size += len(row)
            if size > _LIMIT or len(row) > 16384:
                raise ValueError("The trace exceeds its capture bounds.")
            record = json.loads(row)
            if not isinstance(record, dict) or record.get("schema") != 1:
                raise ValueError("Unknown trace schema.")
            if record.get("kind") == "reply":
                counts["replies"] += 1
                continue
            scope, kinds = record.get("scope"), record.get("segments")
            if (record.get("kind") != "message" or scope not in ("private", "group")
                    or not isinstance(kinds, list) or len(kinds) > 128
                    or any(not isinstance(kind, str) or kind not in _KNOWN_SEGMENTS | {"other"} for kind in kinds)):
                raise ValueError("Invalid message shape.")
            expected = kinds
            if record.get("format") == "cq":
                # Consecutive text segments are represented by a single CQ text span.
                expected = [kind for i, kind in enumerate(kinds) if kind != "text" or not i or kinds[i - 1] != "text"]
                payload = "".join("合成样本" if kind == "text" else "[CQ:" + kind + "]" for kind in kinds)
            else:
                payload = [{"type": kind, "data": {"text": "合成样本"} if kind == "text" else {}} for kind in kinds]
            got = [segment["type"] for segment in normalize({"message": payload})]
            if got != expected:
                raise ValueError("Message normalization changed for a captured shape.")
            counts[scope] += 1
    return {"ok": True, **counts}
