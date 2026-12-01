"""Read-only paging for the group facts shown by the administration console."""
import json
from pathlib import Path


PAGE_SIZE = 40


def _read(path):
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("invalid memory store structure")
    return data


def group_memory_page(data_dir: Path, group_id: str, page: int, query: str):
    store = _read(data_dir / "memory" / "group_facts.json")
    groups = store.get("groups") or {}
    if not isinstance(groups, dict):
        raise ValueError("invalid group facts structure")
    group = groups.get(group_id) or {}
    entries = group.get("entries") or []
    if not isinstance(entries, list):
        raise ValueError("invalid group facts entries")
    original_count = len(entries)
    facts = [e for e in entries if isinstance(e, dict) and str(e.get("text") or "").strip()]
    by_text = query.casefold()
    selected = [e for e in facts if not by_text or by_text in (
        str(e.get("topic") or "") + " " + str(e.get("text") or "")
    ).casefold()]
    selected.sort(key=lambda e: e["ts"] if isinstance(e.get("ts"), (int, float)) else 0,
                  reverse=True)
    pages = max(1, (len(selected) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    start = (page - 1) * PAGE_SIZE
    rows = []
    for row in selected[start:start + PAGE_SIZE]:
        revisions = [str(old.get("text") or "") for old in (row.get("superseded") or [])
                     if isinstance(old, dict) and old.get("text")]
        rows.append({"topic": str(row.get("topic") or ""), "text": str(row["text"]),
                     "ts": row.get("ts"), "status": row.get("status") or "active",
                     "sources": len(row.get("source_event_ids") or []),
                     "historic_summary": bool(row.get("compressed")), "prior_versions": revisions})
    legacy_summary = ""
    if not facts and not query:
        state = _read(data_dir / "group_memory_state.json")
        legacy_summary = str((state.get("group_memory_summary") or {}).get(group_id) or "")
    return {"ok": True, "page": page, "pages": pages, "matched": len(selected), "rows": rows,
            "legacy_summary": legacy_summary,
            "totals": {"facts": len(facts), "source_linked": sum(bool(e.get("source_event_ids")) for e in facts),
                       "archived": sum(e.get("status") == "archived" for e in facts),
                       "pending_review": sum(e.get("status") == "pending_review" for e in facts),
                       "historical_summaries": sum(bool(e.get("compressed")) for e in facts),
                       "invalid": original_count - len(facts)}}
