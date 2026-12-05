# -*- coding: utf-8 -*-
"""Unified post-LLM reply guard pipeline with a shared LLM rewrite budget.

Replaces the fragmented chain of colliding post-checks in ask_openclaw() with
three deterministic stages:
  1. Zero-LLM hard sanitization (echoed system prompt, self-other inversion, tail trope)
  2. Budgeted rewrite gate (max_llm_rewrites=1 across semantic/transcript/novelty/review)
  3. Final safety & unified recovery via reply_policy
Every sub-guard is isolated in try/except and fails open to the last safe draft.
"""
import asyncio
import re
import time

import tingxian
from tingxian.evidence import grounded_state_recap, stated_states, unproven_state_tails, verified_recall
import chat_expression
import reply_policy
from outgoing_sanitize import echoes_prompt
from reply_text import _is_silence
from self_correct import audit, record


_QUESTION_TAIL_RE = re.compile(r"[?？]|吗|呢|什么|啥|谁|哪|怎么|为啥|多少|几点|是不是|能不能|可不可以|行不行")


def _default_is_question(text: str) -> bool:
    return bool(_QUESTION_TAIL_RE.search(str(text or "")))


async def run(answer, ctx: dict) -> tuple[str, dict]:
    """Run unified post-LLM processing. Returns `(final_answer, trace)`."""
    text = str(ctx.get("text") or "")
    messages = ctx.get("messages") or []
    injected = str(ctx.get("injected") or "")
    history = ctx.get("history") or ()
    group_id = ctx.get("group_id")
    speaker_id = str(ctx.get("speaker_id") or "")
    session = str(ctx.get("session") or "")
    dialogue_state = ctx.get("dialogue_state") or {}
    directed = bool(ctx.get("directed"))
    is_question_fn = ctx.get("is_question_fn") or _default_is_question
    is_q = bool(is_question_fn(text))
    long_output = bool(ctx.get("long_output"))
    task_now = bool(ctx.get("task_now"))
    self_ask = ctx.get("self_ask")
    image_urls = ctx.get("image_urls") or ()
    sent_before = ctx.get("sent_before") or ()
    recent_human = ctx.get("recent_human") or ()
    speaker_names = ctx.get("speaker_names")
    call_model = ctx.get("call_model")
    novel_fn = ctx.get("novel_fn")
    fix_inversion_fn = ctx.get("fix_inversion_fn")
    scrub_tail_fn = ctx.get("scrub_tail_fn")
    is_placeholder_fn = ctx.get("is_placeholder_fn")
    build_group_recent_fn = ctx.get("build_group_recent_fn")
    max_rewrites = max(0, int(ctx.get("max_llm_rewrites", 1)))
    rewrite_deadline = ctx.get("rewrite_deadline")

    trace = {
        "guards": [],
        "llm_rewrites": 0,
        "outcome": "ok",
    }
    cur = str(answer or "")
    stage2_modified = False

    async def _counted_call(msgs, **kw):
        if not callable(call_model) or trace["llm_rewrites"] >= max_rewrites:
            return ""
        timeout = float(kw.get("timeout", 8))
        if rewrite_deadline is not None:
            timeout = min(timeout, rewrite_deadline - time.monotonic())
        if timeout <= 0:
            return ""
        trace["llm_rewrites"] += 1
        kw["timeout"] = timeout
        try:
            return await asyncio.wait_for(call_model(msgs, **kw), timeout)
        except (TimeoutError, OSError):
            trace["guards"].append("rewrite_unavailable")
            return ""

    def clean_draft(draft):
        cleaned, hits = audit(draft)
        if hits:
            record(hits, draft)
            trace["guards"].append("self_correct:" + ",".join(hits))
        return cleaned

    # ── Stage 1 · Zero-LLM Hard Clean ───────────────────────────────
    try:
        if echoes_prompt(cur, messages, injected=injected):
            trace["guards"].append("echoes_prompt_pre")
            cur = ""
    except Exception:
        pass
    if cur and not _is_silence(cur):
        cur = clean_draft(cur)

    if cur and not _is_silence(cur) and callable(fix_inversion_fn):
        try:
            fixed = fix_inversion_fn(cur, text)
            if fixed != cur:
                trace["guards"].append("fix_inversion")
                cur = fixed
        except Exception:
            pass

    if cur and not _is_silence(cur) and not task_now and callable(scrub_tail_fn):
        try:
            scrubbed = scrub_tail_fn(cur)
            if scrubbed != cur:
                trace["guards"].append("scrub_tail")
                cur = scrubbed
        except Exception:
            pass

    # ── Stage 2 · Shared Single-Rewrite LLM Gate ────────────────────
    if (directed and (group_id is None or ctx.get("candidate_mode")) and not task_now
            and messages and not image_urls and not cur.strip() and not dialogue_state.get("group_plan")):
        turns = [m for m in messages if m.get("role") != "system"][-5:]
        cur = await _counted_call(
            [{"role": "system", "content": "接着最后一条消息，像平时聊天那样直接说一句。"}, *turns],
            max_tokens=160, timeout=4, chat_fast=True, internal=True,
        ) or ""
        stage2_modified = bool(cur)
    # Priority 1: Attribution & semantic repair (only invokes model if cross_check / needs_review flags)
    if dialogue_state and not long_output and cur and not _is_silence(cur):
        try:
            import reply_review
            prev = cur
            repaired = await reply_review.repair_claims(
                cur, dialogue_state, messages, call_model=_counted_call, long_output=long_output
            )
            if repaired != prev:
                cur = repaired
                stage2_modified = True
                trace["guards"].append("repair_claims")
        except Exception:
            pass

    # Priority 2: Transcript echo repair
    if not long_output and cur and not _is_silence(cur):
        try:
            import reply_review
            prev = cur
            repaired = await reply_review.repair_transcript(
                cur, text, messages, recent_human, sent_before, speaker_names,
                call_model=_counted_call, long_output=long_output,
            )
            if repaired != prev:
                cur = repaired
                stage2_modified = True
                trace["guards"].append("repair_transcript")
        except Exception:
            pass

    # Priority 3a: Placeholder echo guard (fail fast before extra LLM calls)
    if not long_output and callable(is_placeholder_fn) and is_placeholder_fn(cur):
        trace["guards"].append("placeholder_echo")
        if not (directed and is_q):
            trace["outcome"] = "silence"
            return "[[沉默]]", trace
        cur = reply_policy.DIRECT_UNANSWERED
        trace["outcome"] = "recovered"

    # Priority 3b: Repetition / novelty rewrite
    recall_source = ctx.get("expression_user_turns") or ()
    if recall_source and cur:
        states = stated_states(recall_source)
        tails = unproven_state_tails(text,cur,states)
        for start,end in reversed(tails):
            cur = cur[:start]+"。"+cur[end:]
        if tails:
            trace["guards"].append("tingxian:unsupported_state_inference")
        recap = "" if verified_recall(text, cur, recall_source) else grounded_state_recap(text, cur, states)
        if recap:
            cur = recap
            trace["guards"].append("tingxian:grounded_state_recap")
    if (
        (max_rewrites - trace["llm_rewrites"]) > 0
        and not task_now
        and cur
        and not _is_silence(cur)
        and cur != reply_policy.DIRECT_UNANSWERED
        and callable(novel_fn)
        and not verified_recall(text,cur,recall_source)
    ):
        try:
            prev = cur
            rewritten = await novel_fn(
                cur, text, sent_before, messages,
                image_urls=bool(image_urls), long_output=long_output, call_model=_counted_call,
            )
            if rewritten != prev:
                cur = rewritten
                stage2_modified = True
                trace["guards"].append("novel_answer")
        except Exception:
            pass

    # Stage 2.5 · Zero-LLM Experience Guard (deterministic)
    if cur and not _is_silence(cur) and cur != reply_policy.DIRECT_UNANSWERED:
        try:
            import reply_review
            prev = cur
            guarded = reply_review.guard_experience(
                cur, text, history, session=session, speaker_id=speaker_id,
                include_life=True,
            )
            if guarded != prev:
                cur = guarded
                stage2_modified = True
                trace["guards"].append("guard_experience")
                if not directed and group_id is not None and reply_policy.is_degraded_reply(cur):
                    cur = "[[沉默]]"
                    trace["guards"].append("guard_experience_silence")
        except Exception:
            pass

    # Priority 4: Optional group expression review (runs only if rewrite budget remains)
    if (
        (max_rewrites - trace["llm_rewrites"]) > 0
        and group_id
        and not task_now
        and cur
        and not _is_silence(cur)
        and cur != reply_policy.DIRECT_UNANSWERED
        and callable(call_model)
    ):
        try:
            import expression_review as _er
            if dialogue_state:
                from conversation_state import render_context
                g_ctx = render_context(dialogue_state, max_turns=30)
            else:
                g_ctx = build_group_recent_fn(group_id, limit=30) if callable(build_group_recent_fn) else ""
            if isinstance(g_ctx, tuple):
                g_ctx = g_ctx[0]
            need, score, why = _er.needs_review(cur, g_ctx)
            if need:
                async def _review_call(msgs):
                    return await _counted_call(
                        msgs, max_tokens=220, timeout=8, chat_fast=True, internal=True
                    )
                fixed = await _er.review(cur, g_ctx, _review_call, force=True)
                if fixed and fixed != cur:
                    cur = fixed
                    stage2_modified = True
                    trace["guards"].append("expression_review")
            elif score:
                trace["guards"].append("expression_review_skip:" + ",".join(why))
        except Exception:
            pass

    # ── Stage 3 · Final Safety & Unified Recovery ───────────────────
    if stage2_modified and cur and not _is_silence(cur):
        try:
            if echoes_prompt(cur, messages, injected=injected):
                trace["guards"].append("echoes_prompt_post")
                cur = ""
        except Exception:
            pass

    if stage2_modified and cur and not _is_silence(cur):
        cur = clean_draft(cur)

    if ctx.get("ordinary_chat") and cur:
        revision = tingxian.revise(text, cur, sent_before, frame=ctx.get("expression_frame"))
        if revision.edits:
            cur = revision.text
            trace["guards"].extend("tingxian:" + edit.reason for edit in revision.edits)
        trimmed = chat_expression.trim_stock_tail(cur, text, sent_before)
        if trimmed != cur:
            cur = trimmed
            trace["guards"].append("repeated_stock_tail")

    if dialogue_state.get("group_plan") and cur and not _is_silence(cur) and not reply_policy.is_degraded_reply(cur):
        from conversation_state import group_plan_conflict, group_plan_fallback
        if group_plan_conflict(dialogue_state, cur):
            trace["guards"].append("group_plan_conflict")
            cur = group_plan_fallback(dialogue_state)

    if directed and is_q:
        if not str(cur or "").strip() or _is_silence(cur):
            cur = reply_policy.DIRECT_UNANSWERED
            trace["outcome"] = "recovered"
            trace["guards"].append("directed_fallback")
    elif directed and group_id is None and (not cur.strip() or _is_silence(cur)):
        cur = reply_policy.EMPTY_PRIVATE
        trace["outcome"] = "recovered"
    elif not str(cur or "").strip() or _is_silence(cur):
        trace["outcome"] = "silence"

    if trace["guards"] or trace["outcome"] != "ok":
        print(
            "[回复管道] outcome=%s rewrites=%d guards=%s"
            % (trace["outcome"], trace["llm_rewrites"], ",".join(trace["guards"]) or "-"),
            flush=True,
        )

    return cur, trace
