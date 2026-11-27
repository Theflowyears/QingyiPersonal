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
    "valence": {"low": "口吻稍收敛", "mid": "措辞自然", "high": "口吻温和一些"},
    "arousal": {"low": "节奏放缓", "mid": "节奏适中", "high": "节奏稍快"},
    "control": {"low": "表达留有余地", "mid": "表达清楚", "high": "表达更直接"},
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


def _resolve(now=None):
    """The same decision supplies status, the prompt, and its provenance."""
    status = {"active": False, "signoff_granted": False, "signoff": {},
              "mode": "off", "source": "surface", "reasons": [], "ready": None}
    try:
        signoff = ops_channel.expression_authorization()
    except Exception:
        status["reasons"] = ["signoff_unreadable"]
        return status, ""
    status["signoff"] = signoff
    if signoff.get("granted") is not True:
        status["reasons"] = ["no_human_signoff"]
        return status, ""
    mode = signoff["mode"]
    status.update(signoff_granted=True, mode=mode)
    if mode == "reviewed":
        ready, _ = review_status()
        status["ready"] = ready
        if not ready:
            status["reasons"] = ["gates_not_ready"]
            return status, ""

    try:
        state, reason = emotion_shadow.live_state(now=now)
        if state is not None:
            tone = expression_plan.tone_descriptor(state, continuity_ok=True)
            if tone["available"]:
                style = "，".join(_STYLE[dim][value] for dim, value in tone["descriptors"].items()) + "。"
                status.update(active=True, source="emotion")
                return status, _hint(style)
            reason = "state_invalid"
    except Exception:
        reason = "state_unreadable"

    status["reasons"] = [reason]
    if mode == "direct":
        status.update(active=True, source="neutral")
        return status, _hint(_NEUTRAL)
    return status, ""


def gate_status(now=None):
    return _resolve(now=now)[0]


def reply_tone():
    status, block = _resolve()
    return block, status["source"]


def tone_block():
    return reply_tone()[0]
