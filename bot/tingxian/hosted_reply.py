"""Use the shared candidate ranker with the host's provider and safety gates."""

from functools import lru_cache
import os
from pathlib import Path
import time

from outgoing_sanitize import echoes_prompt, strip_control_markers
from reply_policy import is_degraded_reply

from .candidates import read_reply
from .ranking import select
from .style_index import StyleIndex


CANDIDATE_HINT = (
    '这轮闲聊请给两条可独立发送的简短答法，按 JSON 输出，键为 "a" 和 "b"。'
    "两条都接对方刚说的事。a 自然直接，b 可多一点俏皮。"
    "依据已经说清的细节，说到这儿就停。"
    "若要按已有规则使用控制标记或沉默，照原格式给一条。"
)


@lru_cache(maxsize=2)
def _load_index(path):
    try:
        return StyleIndex.load(path)
    except (OSError, ValueError, EOFError) as error:
        print(f"[听弦] 文风索引不可用 {type(error).__name__}", flush=True)
        return None


def _style_index():
    default = Path(__file__).resolve().parents[2] / "tingxian-assets" / "dialogue-zh.f32.gz"
    return _load_index(os.getenv("TINGXIAN_INDEX_PATH") or str(default))


def group_speaker_turns(rows, speaker_id, before_sequence):
    """Use evidence from this speaker, observed before the current group event."""
    if not speaker_id or type(before_sequence) is not int:
        return ()
    return tuple(
        row["text"] for row in rows[-24:]
        if not row.get("is_bot")
        and str(row.get("user_id")) == str(speaker_id)
        and type(row.get("seq")) is int and row["seq"] < before_sequence
        and isinstance(row.get("text"), str) and row["text"].strip()
    )[-8:]


def choose_reply(raw, message, previous, history, messages, *, dialogue_state=None):
    """Keep one draft for the existing outbound pipeline and log its assessment."""
    raw = str(raw or "").strip()
    drafts = read_reply(raw)
    single = drafts == [raw]
    if single and ("[[" in raw or is_degraded_reply(raw) or strip_control_markers(raw) != raw):
        print("[听弦] mode=passthrough candidates=1", flush=True)
        return raw

    # The normal single-reply protocol retains controls. Within an envelope
    # only natural-language options are eligible for delivery.
    if drafts and all(text.strip() == "[[沉默]]" for text in drafts):
        print("[听弦] mode=silence", flush=True)
        return "[[沉默]]"

    started = time.monotonic()
    eligible = [text for text in drafts if "[[" not in text and not is_degraded_reply(text)
                and strip_control_markers(text) == text and not echoes_prompt(text, messages)]
    if dialogue_state and dialogue_state.get("group_plan"):
        from conversation_state import group_plan_conflict, group_plan_fallback
        checked = [text for text in eligible if not group_plan_conflict(dialogue_state, text)]
        if eligible and not checked:
            print("[听弦] mode=group_plan_repair", flush=True)
            return str(group_plan_fallback(dialogue_state) or "").strip()
        eligible = checked
    index = _style_index() if eligible else None
    revision, trace = select(message, eligible, previous, history, index)
    elapsed = (time.monotonic() - started) * 1000
    rejected = sum(bool(row["issues"]) for row in trace) + len(drafts) - len(eligible)
    edits = ",".join(sorted({edit.reason for edit in revision.edits})) if revision else ""
    mode = "plain_checked" if single else "ranked"
    print(f"[听弦] mode={mode} candidates={len(drafts)} rejected={rejected} "
          f"selected={int(revision is not None)} corpus={int(index is not None)} "
          f"elapsed_ms={elapsed:.2f} edits={edits or '-'}", flush=True)
    return revision.text.strip() if revision else ""
