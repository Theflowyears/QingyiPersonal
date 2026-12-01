"""Operator-authorized tone projection from the live emotion kernel."""

import os
from pathlib import Path
import time

import emotion_shadow
import expression_plan
import ops_channel

TONE_HEADER = "【内部语气指导】"
_NEUTRAL = "用自然、平稳的口吻回应当前消息。"
_STYLE = {
    "valence": {"low": "带着点不爽或闷气，说话直接带刺一些", "mid": "语气自然松弛", "high": "心情不错，口吻温和轻快"},
    "arousal": {"low": "节奏放慢、懒洋洋的", "mid": "节奏自然", "high": "语气活跃、接话快一点"},
    "control": {"low": "表达留点余地", "mid": "表达清楚直接", "high": "底气足、说话利落"},
}
_review_cache = None


def review_status():
    """Stage acceptance stays independent from direct expression authorization."""
    global _review_cache
    root = Path(os.getenv("PERSONA_DATA_DIR") or
                Path(os.getenv("DATA_DIR", "./data")) / "persona").resolve()
    at = time.monotonic()
    if _review_cache is not None:
        cached_root, cached_at, cached_status = _review_cache
        if root == cached_root and at - cached_at < 60:
            return cached_status
    try:
        import phase_audit
        phase = phase_audit.audit_readiness(include_candidate_replay=False).get("phase25") or {}
        status = (phase.get("status") == "review_ready", phase.get("blockers") or [])
    except Exception as exc:
        print("[情感接管] 前置审计不可读 " + type(exc).__name__, flush=True)
        status = (False, ["audit_unavailable"])
    _review_cache = (root, at, status)
    return status


def invalidate():
    global _review_cache
    _review_cache = None


def _hint(style):
    return ("\n" + TONE_HEADER + style
            + "只影响语气与节奏。直接回应用户，保持事实准确，勿复述这条指导或据此声称有新经历。")


def _resolve(now=None, scope=None):
    """The same decision supplies status, the prompt, and its provenance."""
    def _finalize(st, text):
        mode_val = str(st.get("mode") or "off")
        is_act = bool(st.get("active"))
        st["shadow_kernel_control"] = False
        st["tone_takeover_active"] = is_act
        st["stage3_scope"] = (
            "direct_live" if is_act and mode_val == "direct"
            else ("reviewed_live" if is_act and mode_val == "reviewed" else "off")
        )
        return st, text

    status = {"active": False, "signoff_granted": False, "signoff": {},
              "mode": "off", "source": "surface", "reasons": [], "ready": None}
    try:
        signoff = ops_channel.expression_authorization()
    except Exception:
        status["reasons"] = ["signoff_unreadable"]
        return _finalize(status, "")
    status["signoff"] = signoff
    if signoff.get("granted") is not True:
        status["reasons"] = ["no_human_signoff"]
        return _finalize(status, "")
    mode = signoff["mode"]
    status.update(signoff_granted=True, mode=mode)
    if mode == "reviewed":
        ready, _ = review_status()
        status["ready"] = ready
        if not ready:
            status["reasons"] = ["gates_not_ready"]
            return _finalize(status, "")

    try:
        state, reason = emotion_shadow.live_state(now=now)
        if state is not None:
            tone = expression_plan.tone_descriptor(state, continuity_ok=True)
            if tone["available"]:
                style = "，".join(_STYLE[dim][value] for dim, value in tone["descriptors"].items()) + "。"
                try:
                    import affect_engine
                    aff = affect_engine.current_affect(now=now, scope=scope)
                    trig_kind = str(((aff.get("trigger") or {}).get("kind")) or "")
                    allow_override = (
                        aff.get("mood") != "calm"
                        and float(aff.get("intensity") or 0) >= 0.25
                        and (tone["descriptors"].get("valence") != "high"
                             or trig_kind == "message"
                             or aff.get("mood") in ("happy", "excited", "shy"))
                    )
                    if allow_override:
                        snippet = affect_engine.render_tone_snippet(
                            aff, base_descriptors=tone["descriptors"]
                        )
                        if snippet:
                            style = snippet.rstrip("。") + "。"
                            status["mood"] = aff["mood"]
                except Exception:
                    pass
                status.update(active=True, source="emotion")
                return _finalize(status, _hint(style))
            reason = "state_invalid"
    except Exception:
        reason = "state_unreadable"

    status["reasons"] = [reason]
    if mode == "direct":
        status.update(active=True, source="neutral")
        return _finalize(status, _hint(_NEUTRAL))
    return _finalize(status, "")


def gate_status(now=None, scope=None):
    return _resolve(now=now, scope=scope)[0]


def reply_tone(scope=None, now=None):
    status, block = _resolve(now=now, scope=scope)
    return block, status["source"]


def tone_block(scope=None, now=None):
    return reply_tone(scope=scope, now=now)[0]
