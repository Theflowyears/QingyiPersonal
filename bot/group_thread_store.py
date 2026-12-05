# -*- coding: utf-8 -*-
"""Trace capture, human annotation store, hot-reloadable rules, and evaluator for group_thread."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid

import safe_store

MAX_TRACES = 200
MAX_ANNOTATIONS = 1000

_RULES_LOCK = threading.Lock()
_RULES_CACHE = {"key": None, "data": None}
_TRACE_LOCK = threading.Lock()
_TRACE_APPEND_COUNTS: dict[str, int] = {}
_EVAL_LOCK = threading.Lock()
_EVAL_CACHE = {"key": None, "result": None}
_TRACE_COMPACT_BYTES = 262144

_EMPTY_RULES = {
    "extra_activities": [],
    "activity_aliases": {},
    "extra_schedule_cues": [],
    "extra_not_names": [],
    "alias_overrides": {},
    "updated_at": 0.0,
}

_LINE_RE = re.compile(
    r"^\s*(?:[#【\[]?(?P<seq>\d+)[】\]]?\s+)?"
    r"(?:\[(?P<stamp>\d{1,2}:\d{2}(?::\d{2})?)\]\s*)?"
    r"(?P<speaker>[^:：()（）@\s]{1,24})"
    r"(?P<meta>(?:\s*@\S+|\s*[（(]回\s*#?\s*\d+[)）])*)?"
    r"\s*[:：]\s*(?P<text>.+?)\s*$"
)
_AT_TOKEN_RE = re.compile(r"@([^\s@()（）:：]+)")
_REPLY_TOKEN_RE = re.compile(r"[（(]回\s*#?\s*(\d+)[)）]")
_OFFSET_RE = re.compile(r"^\+(\d+(?:\.\d+)?)s\s+")


def _store_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")) / "group_thread"


def _rules_path() -> Path:
    return _store_dir() / "rules_override.json"


def _traces_path() -> Path:
    return _store_dir() / "traces.jsonl"


def _annotations_path() -> Path:
    return _store_dir() / "annotations.jsonl"


def _stat_key(path: Path) -> tuple:
    abspath = os.path.abspath(os.fspath(path))
    try:
        st = path.stat()
        return (abspath, st.st_mtime_ns, st.st_size)
    except OSError:
        return (abspath, None, None)


def _invalidate_eval_cache():
    with _EVAL_LOCK:
        _EVAL_CACHE["key"] = None
        _EVAL_CACHE["result"] = None


def _bot_speaker_names() -> set[str]:
    names = {"机器人", "助手", "bot", "BOT"}
    for env_key in ("BOT_DISPLAY_NAME", "BOT_PERSONA_NAME", "BOT_SELF_NAME"):
        val = str(os.getenv(env_key) or "").strip()
        if val:
            names.add(val)
    try:
        import project_config
        for attr in ("BOT_DISPLAY_NAME", "BOT_PERSONA_NAME", "BOT_SELF_NAME"):
            val = str(getattr(project_config, attr, "") or "").strip()
            if val:
                names.add(val)
    except Exception:
        pass
    out = set(names)
    for n in names:
        if n not in {"bot", "BOT"} and not n.endswith("(你)"):
            out.add(f"{n}(你)")
    return out


def _normalize_str_list(items) -> list[str]:
    out = []
    seen = set()
    for raw in items or ():
        val = str(raw or "").strip()
        if not val or val in seen or len(val) > 32:
            continue
        seen.add(val)
        out.append(val)
    return out


def _normalize_str_map(mapping) -> dict[str, str]:
    if not isinstance(mapping, dict):
        return {}
    out = {}
    for k, v in mapping.items():
        ks = str(k or "").strip()
        vs = str(v or "").strip()
        if ks and vs and len(ks) <= 32 and len(vs) <= 48:
            out[ks] = vs
    return out


def _normalize_rules(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    return {
        "extra_activities": _normalize_str_list(data.get("extra_activities")),
        "activity_aliases": _normalize_str_map(data.get("activity_aliases")),
        "extra_schedule_cues": _normalize_str_list(data.get("extra_schedule_cues")),
        "extra_not_names": _normalize_str_list(data.get("extra_not_names")),
        "alias_overrides": _normalize_str_map(data.get("alias_overrides")),
        "updated_at": float(data.get("updated_at") or 0.0),
    }


def load_rules_with_key() -> tuple[dict, tuple]:
    """Load hot-reloadable group_thread lexicons and their cache key."""
    path = _rules_path()
    key = _stat_key(path)
    if key[1] is None:
        with _RULES_LOCK:
            _RULES_CACHE["key"] = None
            _RULES_CACHE["data"] = None
        return dict(_EMPTY_RULES), key

    with _RULES_LOCK:
        if _RULES_CACHE["key"] == key and _RULES_CACHE["data"] is not None:
            return _RULES_CACHE["data"], key

    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        normalized = _normalize_rules(loaded)
    except (OSError, ValueError):
        normalized = dict(_EMPTY_RULES)

    with _RULES_LOCK:
        _RULES_CACHE["key"] = key
        _RULES_CACHE["data"] = normalized
    return normalized, key


def load_rules() -> dict:
    """Load hot-reloadable group_thread lexicons, cached by file mtime_ns/size."""
    return load_rules_with_key()[0]


def save_rules(patch: dict) -> dict:
    """Validate and atomically persist custom group_thread lexicons."""
    path = _rules_path()
    with safe_store.file_transaction(path):
        current = load_rules() if path.exists() else dict(_EMPTY_RULES)
        merged = dict(current)
        if "extra_activities" in patch:
            merged["extra_activities"] = _normalize_str_list(patch.get("extra_activities"))
        if "activity_aliases" in patch:
            merged["activity_aliases"] = _normalize_str_map(patch.get("activity_aliases"))
        if "extra_schedule_cues" in patch:
            merged["extra_schedule_cues"] = _normalize_str_list(patch.get("extra_schedule_cues"))
        if "extra_not_names" in patch:
            merged["extra_not_names"] = _normalize_str_list(patch.get("extra_not_names"))
        if "alias_overrides" in patch:
            merged["alias_overrides"] = _normalize_str_map(patch.get("alias_overrides"))
        merged["updated_at"] = round(time.time(), 3)
        normalized = _normalize_rules(merged)
        if not safe_store.atomic_write_json(path, normalized):
            raise OSError("failed to persist rules_override.json")
    with _RULES_LOCK:
        _RULES_CACHE["key"] = None
        _RULES_CACHE["data"] = None
    _invalidate_eval_cache()
    return load_rules()


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    rows.append(obj)
            except ValueError:
                continue
    except OSError:
        return []
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> bool:
    import tempfile
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            return True
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except OSError:
        return False


def _compact_turn(row: dict) -> dict:
    return {
        "seq": row.get("seq"),
        "event_id": str(row.get("event_id") or ""),
        "message_id": str(row.get("message_id") or ""),
        "user_id": str(row.get("speaker_id") or row.get("user_id") or ""),
        "nickname": str(row.get("speaker_name") or row.get("nickname") or ""),
        "is_bot": (row.get("speaker_role") == "assistant") or bool(row.get("is_bot")),
        "text": str(row.get("text") or "")[:300],
        "ts": float(row.get("occurred_at") or row.get("ts") or 0.0),
        "at_targets": [str(x) for x in (row.get("addressee_ids") or row.get("at_targets") or ()) if str(x)],
        "reply_to": str(row.get("reply_to_message_id") or row.get("reply_to") or ""),
        "self_id": str(row.get("self_id") or "BOT"),
    }


def compact_plan(plan: dict | None) -> dict:
    """Extract serializable fields of a group_plan for storage and UI inspection."""
    if not isinstance(plan, dict) or not plan:
        return {}
    out = {
        "kind": str(plan.get("kind") or ""),
        "stance": str(plan.get("stance") or ""),
        "subject": str(plan.get("subject") or ""),
        "companion_id": str(plan.get("companion_id") or ""),
        "beneficiary": str(plan.get("beneficiary") or ""),
        "beneficiary_id": str(plan.get("beneficiary_id") or ""),
        "activity_name": str(plan.get("activity_name") or ""),
        "cosplay": bool(plan.get("cosplay")),
        "schedule": str(plan.get("schedule") or ""),
        "speaker_id": str(plan.get("speaker_id") or ""),
        "event_ids": list(plan.get("event_ids") or ()),
    }
    return {k: v for k, v in out.items() if v != "" or k == "cosplay"}


def record_trace(
    *,
    group_id,
    dialogue_state: dict,
    aliases: dict | None = None,
    final_reply: str = "",
    guards: list[str] | tuple[str, ...] = (),
    repaired: bool = False,
    elapsed_ms: float = 0.0,
) -> str:
    """Append a bounded real-world group-thread trace for console review and labeling."""
    if not isinstance(dialogue_state, dict):
        return ""
    turns = [_compact_turn(t) for t in (dialogue_state.get("turns") or ())[-14:]]
    if not turns:
        return ""
    speaker_ids = {t["user_id"] for t in turns if t.get("user_id")}
    speaker_ids.update(aid for t in turns for aid in t.get("at_targets") or ())
    alias_subset = {
        str(k): (str(v) if v else None)
        for k, v in (aliases or {}).items()
        if v is None or str(v) in speaker_ids
    }
    plan = compact_plan(dialogue_state.get("group_plan"))
    guard_list = [str(g) for g in (guards or ())]
    flagged = bool(repaired or any("group_plan" in g for g in guard_list))
    trace_id = "tr_" + uuid.uuid4().hex[:12]
    entry = {
        "id": trace_id,
        "ts": round(time.time(), 3),
        "group_id": str(group_id or ""),
        "turns": turns,
        "aliases": alias_subset,
        "plan": plan,
        "final_reply": str(final_reply or "")[:300],
        "guards": guard_list,
        "repaired": bool(repaired),
        "flagged": flagged,
        "elapsed_ms": round(float(elapsed_ms or 0.0), 2),
        "review_status": "unreviewed",
    }
    path = _traces_path()
    p_key = os.path.abspath(os.fspath(path))
    line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
    try:
        with safe_store.file_transaction(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
            with _TRACE_LOCK:
                count = _TRACE_APPEND_COUNTS.get(p_key, 0) + 1
                _TRACE_APPEND_COUNTS[p_key] = count
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            if count >= MAX_TRACES or size > _TRACE_COMPACT_BYTES:
                rows = _read_jsonl(path)
                if len(rows) > MAX_TRACES:
                    _write_jsonl(path, rows[-MAX_TRACES:])
                with _TRACE_LOCK:
                    _TRACE_APPEND_COUNTS[p_key] = 0
        return trace_id
    except Exception:
        return ""


def list_traces(*, limit: int = 50, only_flagged: bool = False) -> list[dict]:
    rows = _read_jsonl(_traces_path())[-MAX_TRACES:]
    if only_flagged:
        rows = [r for r in rows if r.get("flagged")]
    rows.reverse()
    return rows[: max(1, min(200, int(limit or 50)))]


def mark_trace_status(trace_id: str, status: str) -> dict | None:
    path = _traces_path()
    tid = str(trace_id or "").strip()
    if not tid:
        return None
    with safe_store.file_transaction(path):
        rows = _read_jsonl(path)
        updated = None
        for row in rows:
            if row.get("id") == tid:
                row["review_status"] = str(status or "reviewed")
                updated = row
                break
        if updated is not None:
            _write_jsonl(path, rows)
        return updated


def parse_pasted_dialogue(raw_text: str, *, aliases: dict | None = None) -> tuple[list[dict], dict]:
    """Convert pasted group chat lines into normalized turns + inferred alias map."""
    name_to_uid = {}
    for k, v in (aliases or {}).items():
        ks = str(k or "").strip()
        if ks and v:
            name_to_uid[ks] = str(v)

    def _uid_for(name: str) -> str:
        clean = name.strip()
        if clean not in name_to_uid:
            name_to_uid[clean] = "u_%d" % (len(name_to_uid) + 1)
        return name_to_uid[clean]

    turns = []
    base_ts = 1000.0
    cur_ts = base_ts
    bot_names = _bot_speaker_names()
    bot_bare_names = {n.removesuffix("(你)") for n in bot_names}
    lines = [ln for ln in str(raw_text or "").splitlines() if ln.strip()]
    for idx, line in enumerate(lines, 1):
        m = _LINE_RE.match(line)
        if m:
            seq = int(m.group("seq")) if m.group("seq") else idx
            speaker = m.group("speaker").strip()
            meta = m.group("meta") or ""
            body = m.group("text").strip()
        else:
            seq = idx
            speaker = "群友%d" % idx
            meta = ""
            body = line.strip()

        offset_match = _OFFSET_RE.match(body)
        if offset_match:
            cur_ts += float(offset_match.group(1))
            body = body[offset_match.end():].strip()
        else:
            cur_ts += 10.0

        is_bot = speaker in bot_names
        uid = "bot" if is_bot else _uid_for(speaker)

        at_targets = []
        for target_name in _AT_TOKEN_RE.findall(meta):
            if target_name in bot_bare_names:
                at_targets.append("bot")
            else:
                at_targets.append(_uid_for(target_name))

        for inline_at in _AT_TOKEN_RE.findall(body):
            tuid = "bot" if inline_at in bot_bare_names else _uid_for(inline_at)
            if tuid not in at_targets:
                at_targets.append(tuid)

        reply_match = _REPLY_TOKEN_RE.search(meta)
        reply_to = reply_match.group(1) if reply_match else None

        turns.append({
            "seq": seq,
            "event_id": "e%d" % seq,
            "message_id": str(seq),
            "ts": cur_ts,
            "user_id": uid,
            "nickname": speaker,
            "self_id": "bot",
            "is_bot": is_bot,
            "text": body,
            "at_targets": at_targets,
            "reply_to": reply_to,
        })
    return turns, dict(name_to_uid)


def _normalize_turns(raw_turns) -> list[dict]:
    out = []
    for idx, r in enumerate(raw_turns or (), 1):
        if not isinstance(r, dict):
            continue
        seq = r.get("seq")
        if seq is None:
            seq = idx
        eid = str(r.get("event_id") or ("e%s" % seq))
        mid = str(r.get("message_id") or seq)
        out.append({
            "seq": seq,
            "event_id": eid,
            "message_id": mid,
            "ts": float(r.get("ts") or r.get("occurred_at") or (1000.0 + idx * 10)),
            "user_id": str(r.get("user_id") or r.get("speaker_id") or ("u_%d" % idx)),
            "nickname": str(r.get("nickname") or r.get("speaker_name") or ""),
            "self_id": str(r.get("self_id") or "bot"),
            "is_bot": bool(r.get("is_bot") or r.get("speaker_role") == "assistant"),
            "text": str(r.get("text") or ""),
            "at_targets": [str(x) for x in (r.get("at_targets") or r.get("addressee_ids") or ()) if str(x)],
            "reply_to": (str(r.get("reply_to") or r.get("reply_to_message_id") or "") or None),
        })
    return out


def _preview_with_state(
    *,
    turns=None,
    raw_text: str = "",
    aliases: dict | None = None,
    draft: str = "",
    target_seq=None,
) -> tuple[dict, dict | None]:
    """Run live group_thread projection + optional draft conflict check without touching prod."""
    import conversation_state as cs
    import group_thread as gt

    inferred_aliases = dict(aliases or {})
    if turns:
        rows = _normalize_turns(turns)
    else:
        rows, parsed_aliases = parse_pasted_dialogue(raw_text, aliases=inferred_aliases)
        for k, v in parsed_aliases.items():
            inferred_aliases.setdefault(k, v)

    if not rows:
        return {"ok": False, "error": "empty_dialogue"}, None

    target = None
    if target_seq is not None:
        target = next((r for r in rows if str(r.get("seq")) == str(target_seq)), None)
    if target is None:
        target = next((r for r in reversed(rows) if not r.get("is_bot")), rows[-1])

    started = time.perf_counter()
    projected = cs.for_group_reply(
        "preview",
        rows,
        target["text"],
        speaker_id=target["user_id"],
        speaker_nick=target["nickname"],
        seq=target["seq"],
        aliases=inferred_aliases,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    plan = compact_plan(projected.get("group_plan"))
    support = cs.render_support(projected)
    open_sched = bool(gt.open_schedule(projected))
    fallback_line = gt.fallback(projected["group_plan"]) if projected.get("group_plan") else ""
    draft_conflict = None
    if str(draft or "").strip():
        draft_conflict = bool(cs.group_plan_conflict(projected, str(draft).strip()))

    return {
        "ok": True,
        "elapsed_ms": elapsed_ms,
        "turns": rows,
        "aliases": inferred_aliases,
        "target_seq": target.get("seq"),
        "plan": plan,
        "support": support,
        "open_schedule": open_sched,
        "fallback": fallback_line,
        "draft_conflict": draft_conflict,
    }, projected


def preview_dialogue(
    *,
    turns=None,
    raw_text: str = "",
    aliases: dict | None = None,
    draft: str = "",
    target_seq=None,
) -> dict:
    """Run live group_thread projection + optional draft conflict check without touching prod."""
    return _preview_with_state(
        turns=turns,
        raw_text=raw_text,
        aliases=aliases,
        draft=draft,
        target_seq=target_seq,
    )[0]


def list_annotations(*, limit: int = 200) -> list[dict]:
    rows = _read_jsonl(_annotations_path())
    rows.reverse()
    return rows[: max(1, min(MAX_ANNOTATIONS, int(limit or 200)))]


def save_annotation(payload: dict) -> dict:
    """Create or update a human-labeled group-thread training sample."""
    data = payload if isinstance(payload, dict) else {}
    turns = _normalize_turns(data.get("turns"))
    raw_text = str(data.get("raw_text") or "").strip()
    aliases = {
        str(k): (str(v) if v else None)
        for k, v in (data.get("aliases") or {}).items()
        if str(k or "").strip()
    }
    if not turns and raw_text:
        turns, parsed_aliases = parse_pasted_dialogue(raw_text, aliases=aliases)
        for k, v in parsed_aliases.items():
            aliases.setdefault(k, v)
    if not turns:
        raise ValueError("turns_or_raw_text_required")

    exp_in = data.get("expected") if isinstance(data.get("expected"), dict) else {}
    kind = str(exp_in.get("kind") or "").strip()
    expected = {
        "kind": kind,
        "subject": str(exp_in.get("subject") or "").strip(),
        "beneficiary": str(exp_in.get("beneficiary") or "").strip(),
        "activity_name": str(exp_in.get("activity_name") or "").strip(),
        "cosplay": bool(exp_in.get("cosplay")),
        "schedule": str(exp_in.get("schedule") or "").strip(),
        "stance": str(exp_in.get("stance") or ("observer" if kind else "")).strip(),
    }

    draft_checks = []
    for item in data.get("draft_checks") or ():
        if not isinstance(item, dict):
            continue
        d = str(item.get("draft") or "").strip()
        if d:
            draft_checks.append({"draft": d[:300], "should_conflict": bool(item.get("should_conflict"))})

    ann_id = str(data.get("id") or "").strip() or ("ann_" + uuid.uuid4().hex[:12])
    trace_id = str(data.get("trace_id") or "").strip()
    entry = {
        "id": ann_id,
        "ts": round(time.time(), 3),
        "source": str(data.get("source") or ("trace" if trace_id else "manual")),
        "trace_id": trace_id,
        "title": str(data.get("title") or turns[-1].get("text") or ann_id)[:80],
        "turns": turns,
        "aliases": aliases,
        "target_seq": data.get("target_seq"),
        "expected": expected,
        "draft_checks": draft_checks,
        "ideal_reply": str(data.get("ideal_reply") or "").strip()[:300],
        "note": str(data.get("note") or "").strip()[:300],
        "status": str(data.get("status") or "verified"),
    }

    path = _annotations_path()
    with safe_store.file_transaction(path):
        rows = _read_jsonl(path)
        replaced = False
        for i, old in enumerate(rows):
            if old.get("id") == ann_id:
                rows[i] = entry
                replaced = True
                break
        if not replaced:
            rows.append(entry)
        if len(rows) > MAX_ANNOTATIONS:
            rows = rows[-MAX_ANNOTATIONS:]
        if not _write_jsonl(path, rows):
            raise OSError("failed to persist annotations.jsonl")

    if trace_id:
        mark_trace_status(trace_id, "annotated")
    _invalidate_eval_cache()
    return entry


def delete_annotation(ann_id: str) -> bool:
    aid = str(ann_id or "").strip()
    if not aid:
        return False
    path = _annotations_path()
    with safe_store.file_transaction(path):
        rows = _read_jsonl(path)
        kept = [r for r in rows if r.get("id") != aid]
        if len(kept) == len(rows):
            return False
        ok = _write_jsonl(path, kept)
    if ok:
        _invalidate_eval_cache()
    return ok


def _match_expected(expected: dict, plan: dict) -> tuple[bool, str]:
    ek = str(expected.get("kind") or "").strip()
    pk = str(plan.get("kind") or "").strip()
    if not ek:
        return (pk == "", "false_positive" if pk else "ok")
    if not pk:
        return (False, "miss")
    if pk != ek:
        return (False, "wrong_binding")
    if ek in {"schedule", "reschedule", "time_update", "peer_invite"}:
        for field in ("subject", "beneficiary", "activity_name", "schedule"):
            ev = str(expected.get(field) or "").strip()
            if ev and str(plan.get(field) or "").strip() != ev:
                return (False, "wrong_binding")
        if "cosplay" in expected and bool(expected.get("cosplay")) != bool(plan.get("cosplay")):
            return (False, "wrong_binding")
    return (True, "ok")


def evaluate_annotations() -> dict:
    """Evaluate all human-labeled annotations using current group_thread logic."""
    import conversation_state as cs

    ann_path = _annotations_path()
    _, rules_key = load_rules_with_key()
    cache_key = (_stat_key(ann_path), rules_key)
    with _EVAL_LOCK:
        if _EVAL_CACHE["key"] == cache_key and _EVAL_CACHE["result"] is not None:
            return dict(_EVAL_CACHE["result"])

    rows = _read_jsonl(ann_path)
    counts = Counter()
    items = []
    for row in rows:
        preview, projected = _preview_with_state(
            turns=row.get("turns"),
            aliases=row.get("aliases"),
            target_seq=row.get("target_seq"),
        )
        plan = preview.get("plan") or {}
        expected = row.get("expected") or {}
        ok, reason = _match_expected(expected, plan)

        # Also run any labeled draft checks using the already-projected state
        draft_failures = []
        if preview.get("ok") and projected is not None and (row.get("draft_checks") or ()):
            for dc in row.get("draft_checks") or ():
                got_conflict = bool(cs.group_plan_conflict(projected, dc["draft"]))
                if got_conflict != bool(dc["should_conflict"]):
                    draft_failures.append({
                        "draft": dc["draft"],
                        "expected_conflict": bool(dc["should_conflict"]),
                        "actual_conflict": got_conflict,
                    })
        if draft_failures and ok:
            ok = False
            reason = "draft_mismatch"

        counts["total"] += 1
        counts["passed" if ok else "failed"] += 1
        if not ok:
            counts[reason] += 1
        items.append({
            "id": row.get("id"),
            "title": row.get("title"),
            "ok": ok,
            "reason": reason,
            "expected": expected,
            "actual": plan,
            "draft_failures": draft_failures,
        })

    total = counts["total"]
    passed = counts["passed"]
    result = {
        "ok": True,
        "total": total,
        "passed": passed,
        "failed": counts["failed"],
        "accuracy": round(passed / total, 4) if total else 1.0,
        "breakdown": {
            "miss": counts["miss"],
            "false_positive": counts["false_positive"],
            "wrong_binding": counts["wrong_binding"],
            "draft_mismatch": counts["draft_mismatch"],
        },
        "items": items[-100:][::-1],
    }
    with _EVAL_LOCK:
        _EVAL_CACHE["key"] = cache_key
        _EVAL_CACHE["result"] = result
    return dict(result)
