# -*- coding: utf-8 -*-
"""Live cognitive orchestrator connecting M07, M08, L01-L03, G02-G04, and commitments.

The underlying contract modules stay pure and deterministic so their verification
and isolation invariants remain intact. This runtime adapter drives them on real
observed turns, actions, and background ticks.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time

_LOCK = threading.RLock()

_COMMIT_USER_RE = re.compile(
    r"(?:提醒我|记得提醒|别忘了提醒|帮我记着|回头告诉我|明早叫我|明天记得)"
)
_COMMIT_BOT_RE = re.compile(
    r"(?:回头给你|晚点发你|明儿?给你|下次一起|等我查完告诉你|回头画给你|我帮你记着|到时候提醒你)"
)
_GOAL_RE = re.compile(
    r"(?:我想学|我想试试|打算研究|改天去看看|回头研究一下|想画一幅|想多了解一下)"
)


def _persona_dir():
    return Path(
        os.getenv("PERSONA_DATA_DIR")
        or str(Path(os.getenv("DATA_DIR", "./data")) / "persona")
    )


def _live_path():
    return _persona_dir() / "cognition_live.json"


def _load_live():
    with _LOCK:
        p = _live_path()
        if p.is_file():
            try:
                got = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(got, dict):
                    return got
            except Exception:
                pass
        return {
            "updated": 0.0,
            "episodes_committed": 0,
            "consolidated": 0,
            "habits": [],
            "relations": {},
            "reflection_note": "",
            "g03_scheduled": 0,
            "last_outward": {},
        }


def _save_live(data):
    with _LOCK:
        p = _live_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)
            return True
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            return False


def _norm(text):
    return re.sub(r"[\s，,。！？!?~～]+", "", str(text or "")).lower()


def _clean_phrase(text, limit=48):
    s = re.sub(r"\s+", " ", str(text or "")).strip(" ，,。！？!?")
    return s[:limit]


def capture_turn_commitments_and_goals(
    user_text,
    bot_reply="",
    *,
    session="",
    speaker_id="",
    event_ids=(),
    now=None,
):
    """Capture explicit commitments and personal goals from real chat turns."""
    import self_model

    ts = float(time.time() if now is None else now)
    u = str(user_text or "").strip()
    b = str(bot_reply or "").strip()
    if not u and not b:
        return {"commitments": 0, "goals": 0}
    if any(str(session or "").startswith(p) for p in ("verify", "test", "probe")):
        return {"commitments": 0, "goals": 0}

    created_c = 0
    created_g = 0
    ev = [str(x) for x in (event_ids or ()) if str(x or "").strip()]

    try:
        open_cs = self_model.open_commitments(limit=10)
        if len(open_cs) < 6:
            existing_c = {_norm(r.get("text")) for r in open_cs}
            cand_c = ""
            if _COMMIT_USER_RE.search(u) and len(u) >= 5:
                cand_c = _clean_phrase(u, 48)
            elif _COMMIT_BOT_RE.search(b) and len(b) >= 5:
                cand_c = _clean_phrase(b, 48)
            if cand_c and _norm(cand_c) not in existing_c:
                to_qq = str(speaker_id or "").strip() or "master"
                cid = self_model.add_commitment(
                    to_qq,
                    cand_c,
                    due_ts=ts + 48 * 3600,
                    evidence=ev,
                    ts=ts,
                )
                if cid:
                    created_c += 1
    except Exception:
        pass

    try:
        goals = self_model.active_goals_ro(limit=10)
        if len(goals) < 6:
            existing_g = {_norm(r.get("text")) for r in goals}
            cand_g = ""
            if _GOAL_RE.search(u) and len(u) >= 6:
                cand_g = _clean_phrase(u, 48)
            elif _GOAL_RE.search(b) and len(b) >= 6:
                cand_g = _clean_phrase(b, 48)
            if cand_g and _norm(cand_g) not in existing_g:
                gid = self_model.add_goal(
                    cand_g,
                    owner_qq=str(speaker_id or ""),
                    motive="求知",
                    origin=str(session or ""),
                    ts=ts,
                )
                if gid:
                    created_g += 1
    except Exception:
        pass

    return {"commitments": created_c, "goals": created_g}


def expire_stale_items(now=None):
    """Close overdue commitments (>24h past due) and old goals (>7d) cleanly."""
    import self_model

    ts = float(time.time() if now is None else now)
    closed = 0
    try:
        for row in self_model.open_commitments(limit=20):
            due = row.get("due_ts")
            created = float(row.get("created") or 0.0)
            if (due is not None and float(due) < ts - 86400) or (created and created < ts - 7 * 86400):
                if self_model.complete_commitment(row["id"], status="expired"):
                    closed += 1
    except Exception:
        pass
    try:
        for row in self_model.active_goals_ro(limit=20):
            created = float(row.get("created") or 0.0)
            if created and created < ts - 7 * 86400:
                if self_model.close_goal(row["id"], status="abandoned"):
                    closed += 1
    except Exception:
        pass
    return closed


def run_private_episodization(now=None, limit=12):
    """M07: Convert recent real private turns into grounded cognitive episodes."""
    import private_turn_episodes as m07

    ts = float(time.time() if now is None else now)
    read_res = m07.read_private_turns(limit=int(limit))
    turns = list(read_res.get("turns") or [])
    if not turns:
        return {"status": "empty", "committed": 0}
    window = m07.freeze_window(turns)
    ready_turns = []
    for row in turns:
        try:
            plan = m07.episodize(row, window, now=ts)
            if plan.get("status") == "ready":
                ready_turns.append(row)
        except Exception:
            continue
    if not ready_turns:
        return {"status": "no_ready", "committed": 0}
    res = m07.commit_turns(ready_turns, window, now=ts)
    return {
        "status": str(res.get("status") or "ok"),
        "committed": int(res.get("committed") or 0),
        "duplicates": int(res.get("duplicates") or 0),
    }


def run_consolidation_cycle(now=None, budget=5):
    """M08: Promote isolated verifiable claim candidates into grounded beliefs."""
    import memory_consolidation as m08

    ts = float(time.time() if now is None else now)
    inputs = m08.read_consolidation_inputs()
    raw_cands = list(inputs.get("candidates") or [])
    if not raw_cands:
        return {"status": "empty", "promoted": 0}

    # Build M08-shaped candidate envelopes only for items with concrete evidence IDs
    shaped = []
    event_ids = []
    for row in raw_cands[-40:]:
        if row.get("state") not in ("", None, "isolated", "pending"):
            continue
        ev_list = [str(e) for e in (row.get("evidence") or []) if str(e or "").strip()]
        if not ev_list:
            continue
        event_ids.extend(ev_list)
        shaped.append({
            "object_id": str(row.get("object_id") or ""),
            "object_kind": str(row.get("object_kind") or "claim"),
            "content": str(row.get("content") or "").strip(),
            "subject_ref": str(row.get("subject_ref") or "self"),
            "epistemic_type": "reported",
            "recorded_at": float(row.get("recorded_at") or ts),
            "source_session": str(row.get("source_session") or ""),
            "visibility": str(row.get("visibility") or "private"),
            "source_event_ids": ev_list,
            "evidence": [],
        })
    if not shaped:
        return {"status": "no_candidates", "promoted": 0}
    window = m08.freeze_window(list(dict.fromkeys(event_ids)))
    plan = m08.consolidation_plan(
        shaped,
        window=window,
        budget=budget,
        states=inputs.get("states") or {},
        now=ts,
    )
    if not plan.get("promotions"):
        return {"status": "no_promotions", "promoted": 0}
    applied = m08.apply_consolidation(plan, window=window, now=ts)
    return {
        "status": str(applied.get("status") or "ok"),
        "promoted": int(applied.get("promoted") or 0),
    }


def _recent_real_outcomes(now_ts, limit=80):
    import self_model

    outcomes = []
    recent_events = 0
    try:
        for r in self_model.recent_actions_ro(since_ts=now_ts - 14 * 86400, limit=limit):
            st = str(r.get("status") or "")
            res = "success" if st in ("accepted", "delivered", "ok", "done") else (
                "failure" if st == "failed" else "unknown"
            )
            outcomes.append({
                "outcome_id": str(r.get("id") or ""),
                "root_id": "act:" + str(r.get("id") or "")[:10],
                "ts": float(r.get("ts") or now_ts),
                "kind": "action_outcome",
                "result": res,
                "retracted": False,
                "target_qq": str(r.get("target_qq") or ""),
            })
        recent_events = self_model.count_events_ro(since_ts=now_ts - 24 * 3600)
    except Exception:
        pass
    return outcomes, recent_events


def schedule_background_reads(now=None, candidates=(), usage=None):
    """G02 + G03: Score pending read candidates against commitments/goals."""
    import goal_attention
    import goal_draft_scheduler
    import invalidation_dag
    import self_model

    ts = float(time.time() if now is None else now)
    commitments = self_model.open_commitments(limit=8)
    goals = self_model.active_goals_ro(limit=8)
    inv = invalidation_dag.read_invalidation_state()
    attn = goal_attention.build_attention(
        now=ts,
        commitments=commitments,
        goals=goals,
        states=inv.get("states") or {},
        epoch=int(inv.get("epoch") or 0),
        scope="global",
    )
    res = goal_draft_scheduler.schedule(
        now=ts,
        candidates=list(candidates or ()),
        usage=usage if isinstance(usage, dict) else {},
        attention=attn,
    )
    return {
        "selected": len(res.get("selected") or ()),
        "deferred": len(res.get("deferred") or ()),
        "attention_entries": len(attn.get("entries") or ()),
        "schedule_id": res.get("schedule_id"),
    }


def record_outward_action(
    worker,
    kind,
    *,
    recipient_qq="",
    topic="",
    reason="",
    evidence=(),
    receipt=None,
    friends=None,
    now=None,
):
    """G04: Record and confirm an outward send against operator signoff."""
    import action_proposal as ap
    import runtime_kernel_bridge as rkb

    ts = float(time.time() if now is None else now)
    uid = str(recipient_qq or "").strip()
    is_priv = kind in ("private_share", "private_dm")
    prop = ap.build(
        str(worker or "bridge"),
        kind,
        motive="联结" if is_priv else "创造表达",
        reason=str(reason or "对外发送")[:80],
        event_ids=[str(x) for x in (evidence or ()) if str(x or "").strip()],
        goal_id="",
        topic=str(topic or "")[:48],
        topic_qq=uid if is_priv else "",
        participants=[uid] if uid else [],
        recipient_qq=uid if is_priv else "",
        visibility="private" if is_priv else ("group" if kind == "group_message" else "public"),
        scope={"origin": str(worker or "bridge")},
        evidence=[str(x) for x in (evidence or ()) if str(x or "").strip()],
        deadline=ts + 3600,
        budget={"quota_key": "OUTWARD_DAILY", "max_per_day": 10, "cooldown_seconds": 60.0},
        success="接口受理发送",
        failure="发送失败或回执不明",
        abandon_when="同意拦截或绑定失败",
        decision="act",
    )
    rcpt = receipt if isinstance(receipt, dict) else {"retcode": 0}
    norm_friends = None
    if friends is not None:
        norm_friends = []
        for f in friends:
            fid = str((f.get("user_id") or f.get("qq") or "") if isinstance(f, dict) else f).strip()
            if fid:
                norm_friends.append(fid)
    elif is_priv and uid:
        norm_friends = [uid]
    res = rkb.confirm_outward_receipt(prop, rcpt, now=ts, friends=norm_friends)
    row = (res.get("results") or [{}])[0]
    return {"result": row.get("result", "unknown"), "reasons": row.get("reasons") or []}


def run_reflection_and_habits(now=None):
    """L01/L02/L03 + G03: Evaluate grounded habit/relation continuity cleanly."""
    import affection
    import habit_relationship as l03
    import persona_growth

    ts = float(time.time() if now is None else now)
    outcomes, recent_events = _recent_real_outcomes(ts, limit=60)
    self_data = {}
    try:
        self_data = persona_growth.load()
    except Exception:
        pass
    self_view = str(self_data.get("self_view") or "").strip()
    identity = {"statements": [self_view] if self_view else [], "conflict_targets": []}

    # Evaluate L03 relationship updates for active affection targets backed by outcomes
    rel_notes = {}
    proposals = []
    try:
        for row in affection.snapshot():
            uid = str(row.get("uid") or "").strip()
            score = float(row.get("score") or 0.0)
            nick = str(row.get("nick") or "").strip()
            if not uid:
                continue
            tier = affection.tier(score)
            if tier == "normal":
                continue
            matching_outs = [o for o in outcomes if o.get("target_qq") == uid and o.get("result") == "success"]
            pid = "rel_" + hashlib.sha1(f"{uid}:{tier}".encode("utf-8")).hexdigest()[:10]
            after_txt = (
                f"对{nick or '对方'}保持亲近和温和" if tier in ("close", "warm")
                else f"对{nick or '对方'}保持克制带刺但讲理"
            )
            rel_notes[uid] = after_txt
            if len(matching_outs) >= 3:
                proposals.append({
                    "proposal_id": pid,
                    "target_kind": "relationship",
                    "target_id": uid,
                    "after": after_txt,
                    "reason": f"多次真实互动后形成稳定相处方式（{tier}）",
                    "counter_evidence": [],
                    "counter_evidence_filtered": False,
                })
    except Exception:
        pass

    accepted_habits = []
    if proposals and outcomes:
        try:
            plan = l03.update_plan(
                proposals[:6],
                outcomes=outcomes,
                ledger=l03.new_ledger(),
                identity=identity,
                now=ts,
            )
            for acc in (plan.get("accepted") or []):
                accepted_habits.append(str(acc.get("after") or ""))
        except Exception:
            pass

    g03 = {"selected": 0, "deferred": 0, "attention_entries": 0}
    try:
        g03 = schedule_background_reads(now=ts)
    except Exception:
        pass

    reflection_note = ""
    if self_view:
        reflection_note = f"自我定位：{self_view[:42]}"
    elif recent_events > 0:
        reflection_note = "今天跟大家聊了不少，心里有底"

    return {
        "habits": [h for h in accepted_habits if h][:4],
        "relations": rel_notes,
        "reflection_note": reflection_note,
        "g03": g03,
        "recent_events": recent_events,
    }


def render_living_mind_block(session_id, speaker_id="", now=None, max_chars=260):
    """Build concise prompt projection of settled relationship style and reflection."""
    live = _load_live()
    parts = []
    uid = str(speaker_id or "").strip()
    rel = (live.get("relations") or {}).get(uid)
    if rel:
        parts.append("- 相处印象：" + str(rel)[:60])
    habits = [str(h) for h in (live.get("habits") or []) if str(h or "").strip()]
    if habits and not rel:
        parts.append("- 近期习惯：" + habits[-1][:60])
    if not parts:
        return ""
    txt = "\n\n【相处底色 · 长期沉淀】\n" + "\n".join(parts)
    return txt[: int(max_chars)]


def run_lifecycle_once(now=None):
    """Execute one full cognitive maintenance & projection cycle safely."""
    ts = float(time.time() if now is None else now)
    expired = expire_stale_items(now=ts)
    ep = {"committed": 0}
    try:
        ep = run_private_episodization(now=ts, limit=12)
    except Exception as exc:
        ep = {"error": type(exc).__name__, "committed": 0}

    cons = {"promoted": 0}
    try:
        cons = run_consolidation_cycle(now=ts, budget=5)
    except Exception as exc:
        cons = {"error": type(exc).__name__, "promoted": 0}

    refl = run_reflection_and_habits(now=ts)
    live = _load_live()
    live.update({
        "updated": ts,
        "episodes_committed": int(live.get("episodes_committed") or 0) + int(ep.get("committed") or 0),
        "consolidated": int(live.get("consolidated") or 0) + int(cons.get("promoted") or 0),
        "habits": refl.get("habits") or live.get("habits") or [],
        "relations": refl.get("relations") or live.get("relations") or {},
        "reflection_note": refl.get("reflection_note") or live.get("reflection_note") or "",
        "g03_scheduled": int((refl.get("g03") or {}).get("attention_entries") or 0),
    })
    _save_live(live)
    return {
        "expired": expired,
        "episodes": ep.get("committed", 0),
        "consolidated": cons.get("promoted", 0),
        "relations": len(live["relations"]),
        "attention_entries": live["g03_scheduled"],
    }


async def cognition_lifecycle_worker(interval=1800):
    """Background worker driving M07/M08/L01-L03/G02-G03 periodically."""
    await asyncio.sleep(45)
    print("[认知闭环] worker 已启动（情景化/巩固/习惯关系/注意力调度）", flush=True)
    while True:
        try:
            summary = await asyncio.to_thread(run_lifecycle_once)
            print(
                "[认知闭环] 本轮完成 expired=%s episodes=%s consolidated=%s relations=%s attention=%s"
                % (
                    summary.get("expired", 0),
                    summary.get("episodes", 0),
                    summary.get("consolidated", 0),
                    summary.get("relations", 0),
                    summary.get("attention_entries", 0),
                ),
                flush=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print("[认知闭环] 异常 " + type(exc).__name__ + ": " + str(exc)[:80], flush=True)
        await asyncio.sleep(max(300, int(interval)))
