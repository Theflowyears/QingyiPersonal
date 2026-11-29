# -*- coding: utf-8 -*-
"""Unified outbound text preparation across QQ group, quote-reply, private, and Direct-Chat."""
import reply_policy
from outgoing_sanitize import strip_control_markers
from reply_text import (
    _is_silence,
    _strip_transcript_meta,
    _text_is_echo,
    limit_tone_particles,
    scrub_silence,
    strip_emoji,
)


def prepare_outbound_text(
    text,
    *,
    channel: str,
    reply_profile: str = "chat",
    recent_human=(),
    speaker_names=None,
    group_context="",
    dialogue_state=None,
    report: bool = False,
    already_delivered_fn=None,
    is_question: bool = False,
) -> dict:
    """Sanitize, attribute-check, strip meta, and dedupe an outbound reply.

    channel: 'group' | 'group_quote' | 'private' | 'direct_chat'
    Returns {'ok': bool, 'text': str, 'reason': str}.
    """
    raw = str(text or "")
    if _is_silence(raw):
        return {"ok": False, "text": "", "reason": "silence"}

    profile = str(reply_profile or "chat")
    if profile in ("long", "task"):
        cleaned = raw
    else:
        cleaned = limit_tone_particles(scrub_silence(strip_emoji(raw)))

    # 1. Hard mechanism residue strip + ledger record
    try:
        import self_correct
        orig = cleaned
        cleaned, hits = self_correct.audit(orig)
        if hits:
            self_correct.record(hits, orig)
    except Exception:
        cleaned = strip_control_markers(cleaned)

    if _is_silence(cleaned):
        return {"ok": False, "text": "", "reason": "silence"}

    # 2. Attribution cross-check for group messages when context is supplied
    if channel in ("group", "group_quote") and cleaned and group_context:
        try:
            import claim_check
            before = cleaned
            ctx_txt = group_context[0] if isinstance(group_context, tuple) else group_context
            verdict = claim_check.cross_check(before, ctx_txt, dialogue_state)
            if verdict.get("mismatches"):
                cleaned = verdict.get("text", cleaned)
                try:
                    import self_correct
                    self_correct.record(["attribution_mismatch"], before)
                except Exception:
                    pass
        except Exception:
            pass

    # 3. Strip transcript meta ([HH:MM] Name: ...) unless long/task private/direct code output
    if profile not in ("long", "task"):
        maybe_clean, changed_meta = _strip_transcript_meta(
            cleaned, speaker_names if channel.startswith("group") else None
        )
        if changed_meta:
            cleaned = maybe_clean

    if not str(cleaned or "").strip():
        if channel == "group_quote" and is_question:
            cleaned = reply_policy.DIRECT_UNANSWERED
        else:
            return {"ok": False, "text": "", "reason": "empty_after_clean"}

    # 4. Human echo guard (group & private only; never block reports or direct_chat)
    if channel in ("group", "private") and not report and recent_human:
        if _text_is_echo(cleaned, recent_human):
            return {"ok": False, "text": "", "reason": "echo"}

    # 5. Duplicate reply guard (bypassed when report=True)
    if not report and callable(already_delivered_fn) and already_delivered_fn(cleaned):
        return {"ok": False, "text": "", "reason": "duplicate"}

    return {"ok": True, "text": cleaned, "reason": "ok"}


def split_qq_text(text, limit=3500):
    """Keep all characters and prefer paragraph or sentence boundaries."""
    limit = max(1, int(limit))
    rest = str(text)
    parts = []
    while len(rest) > limit:
        head = rest[:limit]
        cut = max(head.rfind("\n\n"), head.rfind("\n"), head.rfind("。"),
                  head.rfind("！"), head.rfind("？")) + 1
        if cut < max(1, limit // 2):
            cut = limit
        parts.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        parts.append(rest)
    return parts


def split_direct_bubbles(
    text: str,
    *,
    burst_lines=None,
    split_fn=None,
    has_stickers: bool = False,
) -> list[str]:
    """Build ordered Direct-Chat bubbles with unified fallback when text & stickers are empty."""
    bubbles = []
    if burst_lines:
        for ln in burst_lines:
            c = strip_control_markers(str(ln or "")).strip()
            if c and not _is_silence(c):
                bubbles.append(c)
    if bubbles:
        return bubbles

    cleaned = str(text or "").strip()
    if not cleaned and not has_stickers:
        cleaned = reply_policy.recover("empty_private")
    if not cleaned:
        return []
    if callable(split_fn):
        try:
            bubbles = split_fn(cleaned) or []
        except Exception:
            bubbles = [cleaned]
    if cleaned and not bubbles:
        bubbles = [cleaned]
    return bubbles
