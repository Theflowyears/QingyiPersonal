"""Deterministic, caller-acknowledged reads of an accessible history."""

import hashlib
import json
import re

from .driver import MAX_VALUE
from .workflow import LINE_BREAK, READ_FEATURES, validate


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def poll(driver, pid, plan, cursor=None, *, checkpoints=False, snapshot=None):
    """The caller saves the returned cursor only after consuming the events."""
    guards = validate(plan)
    if plan["feature"] not in READ_FEATURES:
        raise ValueError("Polling requires a chat.read or space.read plan.")
    scope = _hash(json.dumps(plan, ensure_ascii=True, sort_keys=True))
    size = 0
    if cursor is not None:
        match = re.fullmatch(r"([a-f0-9]{64})\.([0-9]{1,4})\.([a-f0-9]{64})", cursor)
        if match is None or match[1] != scope or int(match[2]) > MAX_VALUE:
            raise ValueError("The cursor is invalid or belongs to another view.")
        size = int(match[2])
    visible = snapshot if snapshot is not None else driver.request(pid, "read", plan["receipt"], guards=guards)
    if cursor is not None and (len(visible) < size or _hash(visible[:size]) != match[3]
                               or (0 < size < len(visible)
                                   and visible[size - 1] not in "\r\n" and visible[size] not in "\r\n")):
        return {"status": "gap", "cursor": cursor, "events": []}

    terminated = plan.get("line_mode") == "terminated"
    events = []
    offset = size
    row = sum(1 for _ in LINE_BREAK.finditer(visible, 0, size)) if checkpoints else 0
    for separator in LINE_BREAK.finditer(visible, size):
        if cursor is not None and separator.start() > offset:
            events.append(_event(scope, offset, visible[offset:separator.start()]))
            if checkpoints:
                events[-1]["cursor"] = _cursor(scope, visible[:separator.end()])
                events[-1]["row"] = row
        offset = separator.end()
        row += 1
    if not terminated:
        if cursor is not None and offset < len(visible):
            events.append(_event(scope, offset, visible[offset:]))
            if checkpoints:
                events[-1]["cursor"] = _cursor(scope, visible)
                events[-1]["row"] = row
        offset = len(visible)
    if cursor is None:
        status = "anchored"
    elif events:
        status = "observed"
    elif offset < len(visible):
        status = "awaiting_line"
    else:
        status = "unchanged"
    return {"status": status, "cursor": _cursor(scope, visible[:offset]), "events": events}


def _event(scope, offset, text):
    return {"id": _hash(f"{scope}:{offset}:{_hash(text)}"), "text": text}


def _cursor(scope, visible):
    return f"{scope}.{len(visible)}.{_hash(visible)}"
