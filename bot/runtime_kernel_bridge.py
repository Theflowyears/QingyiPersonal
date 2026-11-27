# -*- coding: utf-8 -*-
"""实时运行适配器：把纯函数内核契约（C04/G02/G04）接到在线读路径与回执确认。

纯契约模块（work_state/goal_attention/outward_release）有严格的静态纯度锁，
禁止在自身内部访问 SQLite/os/ops_channel。本模块作为薄适配层：
1. 只读读取 self_model / invalidation_dag / emotion_shadow，构建有界的工作状态注入块；
2. 消费 ops_channel 的逐类对外授权账本，驱动 outward_release.release_gate / confirm_results。
"""
import time

import emotion_dynamics as ed
import emotion_shadow
import goal_attention
import invalidation_dag
import ops_channel
import outward_release
import self_model
import work_state


def _project_live_emotion(at):
    try:
        state, _reason = emotion_shadow.live_state(now=at)
    except Exception:
        return None
    if not isinstance(state, dict):
        return None
    if not all(isinstance(state.get(dim), (int, float)) for dim in ed.DIMENSIONS):
        return None
    emo = {dim: float(state[dim]) for dim in ed.DIMENSIONS}
    emo["at"] = float(at)
    return emo


def working_state_block(session_id, *, now=None, max_chars=360):
    """为实时回复路径生成有界工作状态提示块；无 open 承诺/active 目标时返回空串。"""
    at = time.time() if now is None else float(now)
    commitments = self_model.open_commitments(limit=8)
    goals = self_model.active_goals_ro(limit=8)
    if not commitments and not goals:
        return ""

    inv = invalidation_dag.read_invalidation_state()
    states = inv.get("states") or {}
    epoch = int(inv.get("epoch") or 0)
    scope = str(session_id or "")

    attn = goal_attention.build_attention(
        now=at,
        commitments=commitments,
        goals=goals,
        states=states,
        epoch=epoch,
        scope=scope,
    )
    if not attn.get("entries"):
        return ""

    emo = _project_live_emotion(at)
    snap = work_state.build_snapshot(
        now=at,
        emotion=emo,
        commitments=commitments,
        goals=goals,
        states=states,
        epoch=epoch,
        scope=scope,
    )
    rendered = work_state.render_injection(
        snap,
        states=states,
        epoch=epoch,
        scope=scope,
        max_state_chars=max_chars,
    )
    text = ((rendered.get("state") or {}).get("text") or "").strip()
    if not text:
        return ""
    return "\n\n" + text


def outward_gate_status(now=None):
    """读取人工对外授权账本并返回 outward_release.release_gate 投影。"""
    at = time.time() if now is None else float(now)
    signoff = ops_channel.outward_release_authorization()
    return outward_release.release_gate(now=at, signoff=signoff)


def confirm_outward_receipt(proposal, receipt, *, now=None, prior_result=None, friends=None):
    """结合当前对外授权门与真实回执确认对外行动结果（发出!=送达）。"""
    at = time.time() if now is None else float(now)
    gate = outward_gate_status(now=at)
    record = {"proposal": proposal, "receipt": receipt}
    if prior_result is not None:
        record["prior_result"] = prior_result
    return outward_release.confirm_results(
        now=at,
        records=[record],
        gate=gate,
        friends=friends,
    )
