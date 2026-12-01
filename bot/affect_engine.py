# -*- coding: utf-8 -*-
"""Real-time evidence-grounded affect and emotional-outreach engine.

Works alongside the frozen `emotion_shadow` ledger without mutating
`emotion_shadow_v2.db` or `emotion_dynamics.PARAMETERS`.
All state impulses come from attributable observed events (messages, tool
outcomes, validated valence annotations) and decay deterministically over time.
"""
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import emotion_core as _ec

_LOCK = threading.RLock()
_CACHE = {"path": None, "sig": None, "data": None}

DIMENSIONS = ("valence", "arousal", "warmth", "irritation")
BASELINE = {"valence": 0.0, "arousal": 0.30, "warmth": 0.10, "irritation": 0.0}
TAU_SECONDS = {"valence": 5400.0, "arousal": 2400.0, "warmth": 7200.0, "irritation": 2400.0}
BOUNDS = {
    "valence": (-1.0, 1.0),
    "arousal": (0.0, 1.0),
    "warmth": (-1.0, 1.0),
    "irritation": (0.0, 1.0),
}

_MAX_TRIGGERS = 12
_MAX_CONSUMED = 64

# ── Attributable conversational cue patterns ────────────────────────────────
_STRONG_ANGER_WORDS = (
    "闭嘴", "滚开", "滚蛋", "烦死了", "讨厌你", "真蠢", "真傻", "智障",
    "废物", "垃圾", "有病", "别烦我", "去死", "臭鱼", "死鱼",
)
_ANNOY_TEASE_WORDS = (
    "胖", "肥鱼", "肥鲸", "圆滚滚", "好重", "猪头", "真笨", "蠢鱼",
    "嫌弃", "懒死", "废柴", "无聊", "难吃", "说错了", "你理解错了",
    "胡说", "乱说", "瞎编", "不理你了", "算了不跟你说", "别说话",
)
_SULK_DISMISS_WORDS = (
    "不理你", "算了不跟你说", "一边去", "别吵", "不需要你", "无所谓", "敷衍",
)
_SHY_AFFECTION_WORDS = (
    "喜欢你", "最喜欢你", "爱你", "亲亲", "抱抱", "贴贴", "想你", "摸摸头",
    "揉揉", "好可爱", "真可爱", "小可爱", "宝贝", "宝宝真好", "乖",
)
_PRAISE_JOY_WORDS = (
    "真棒", "你好棒", "本鱼真棒", "你真棒", "好厉害", "你好厉害", "太厉害",
    "谢谢你", "谢谢", "辛苦了", "你帮大忙", "帮大忙", "聪明", "机智",
    "太好了", "出货", "白米饭", "好吃", "买给你", "带你吃", "请你吃",
    "赞", "神了", "完美",
)
_EXCITE_WORDS = (
    "哈哈", "笑死", "好耶", "冲鸭", "牛逼", "欧皇", "出货了", "发财",
    "中奖", "太爽了", "激动", "绝了",
)
_DISTRESS_WORDS = (
    "痛苦", "难受", "心里不好受", "撑不住", "熬不住", "崩溃", "喘不过气",
    "好累", "被骂", "哭了", "想哭", "生病", "发烧", "头疼", "失眠",
    "委屈", "好烦", "糟糕",
)
_LIVELY_BANTER_WORDS = ("哈哈", "笑死", "好耶", "牛", "确实", "草")

_TONE_SNIPPETS = {
    "angry": "心里正窝着火，语气直接带刺，该怼就怼、不憋着当老好人",
    "annoyed": "有点不爽和嘴硬，说话带点小脾气和嫌弃，别太客气",
    "sulking": "有点小委屈和别扭，话里带着点闷气但心里还是在意对方",
    "excited": "心情特别好、有点藏不住得意，口吻温和又轻快活泼，愿意多接两句",
    "happy": "心情不错，口吻温和轻快，带点小得意和松弛感",
    "shy": "被夸得有点不好意思，口吻温和带点傲娇硬撑，藏不住开心",
    "concerned": "对方状态不太好，语气放软、认真听，先别开玩笑",
}

_PLAN_MOOD_MAP = {
    "angry": "annoyed",
    "annoyed": "annoyed",
    "sulking": "annoyed",
    "excited": "happy",
    "happy": "happy",
    "shy": "shy",
    "concerned": "calm",
    "calm": "calm",
}


def _now_ts(now=None):
    return float(time.time() if now is None else now)


def _persona_dir():
    return Path(
        os.getenv("PERSONA_DATA_DIR")
        or str(Path(os.getenv("DATA_DIR", "./data")) / "persona")
    )


def _state_path():
    return _persona_dir() / "affect_state.json"


def _default_state(at=None):
    ts = _now_ts(at)
    return {
        "at": ts,
        "valence": BASELINE["valence"],
        "arousal": BASELINE["arousal"],
        "warmth": BASELINE["warmth"],
        "irritation": BASELINE["irritation"],
        "last_candidate_at": 0.0,
        "recent_triggers": [],
        "per_person": {},
        "outreach_log": {
            "day": _day_key(ts),
            "count": 0,
            "last_ts": 0.0,
            "per_target": {},
            "consumed_triggers": [],
        },
    }


def _day_key(ts):
    return time.strftime("%Y-%m-%d", time.gmtime(float(ts) + 8 * 3600))


def _hk_hour(ts):
    return time.gmtime(float(ts) + 8 * 3600).tm_hour


def _clamp(dim, value):
    low, high = BOUNDS[dim]
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = BASELINE[dim]
    if not math.isfinite(v):
        v = BASELINE[dim]
    return max(low, min(high, v))


def _normalize_state(raw, now=None):
    base = _default_state(now)
    if not isinstance(raw, dict):
        return base
    ts = raw.get("at")
    try:
        ts_val = float(ts) if ts is not None else _now_ts(now)
    except (TypeError, ValueError):
        ts_val = _now_ts(now)
    base["at"] = ts_val if math.isfinite(ts_val) and ts_val > 0 else _now_ts(now)
    for dim in DIMENSIONS:
        base[dim] = _clamp(dim, raw.get(dim, BASELINE[dim]))
    try:
        base["last_candidate_at"] = max(0.0, float(raw.get("last_candidate_at") or 0.0))
    except (TypeError, ValueError):
        base["last_candidate_at"] = 0.0
    triggers = raw.get("recent_triggers")
    if isinstance(triggers, list):
        base["recent_triggers"] = [t for t in triggers if isinstance(t, dict)][-_MAX_TRIGGERS:]
    pp = raw.get("per_person")
    if isinstance(pp, dict):
        cleaned_pp = {}
        for uid, row in list(pp.items())[-40:]:
            if not isinstance(row, dict) or not str(uid).strip():
                continue
            cleaned_pp[str(uid)] = {
                "at": float(row.get("at") or base["at"]),
                "valence": _clamp("valence", row.get("valence", 0.0)),
                "arousal": _clamp("arousal", row.get("arousal", BASELINE["arousal"])),
                "warmth": _clamp("warmth", row.get("warmth", 0.0)),
                "irritation": _clamp("irritation", row.get("irritation", 0.0)),
                "mood": str(row.get("mood") or "calm"),
                "intensity": max(0.0, min(1.0, float(row.get("intensity") or 0.0))),
                "summary": str(row.get("summary") or "")[:60],
                "event_id": str(row.get("event_id") or ""),
            }
        base["per_person"] = cleaned_pp
    log = raw.get("outreach_log")
    if isinstance(log, dict):
        out_log = base["outreach_log"]
        day = str(log.get("day") or out_log["day"])
        if day == _day_key(now or base["at"]):
            out_log["day"] = day
            out_log["count"] = max(0, int(log.get("count") or 0))
        else:
            out_log["day"] = _day_key(now or base["at"])
            out_log["count"] = 0
        try:
            out_log["last_ts"] = max(0.0, float(log.get("last_ts") or 0.0))
        except (TypeError, ValueError):
            out_log["last_ts"] = 0.0
        pt = log.get("per_target")
        if isinstance(pt, dict):
            cleaned_pt = {}
            for k, v in pt.items():
                try:
                    fv = float(v)
                    if math.isfinite(fv) and fv > 0:
                        cleaned_pt[str(k)] = fv
                except (TypeError, ValueError):
                    pass
            out_log["per_target"] = cleaned_pt
        ct = log.get("consumed_triggers")
        if isinstance(ct, list):
            out_log["consumed_triggers"] = [str(x) for x in ct if str(x)][-_MAX_CONSUMED:]
    return base


def _load(now=None):
    with _LOCK:
        path = _state_path()
        try:
            st = path.stat()
            sig = (round(st.st_mtime, 4), st.st_size)
        except OSError:
            sig = None
        if sig is not None and _CACHE["path"] == str(path) and _CACHE["sig"] == sig and _CACHE["data"] is not None:
            return _normalize_state(json.loads(json.dumps(_CACHE["data"])), now=now)
        raw = None
        if sig is not None:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                raw = None
        data = _normalize_state(raw, now=now)
        _CACHE.update({"path": str(path), "sig": sig, "data": data})
        return _normalize_state(json.loads(json.dumps(data)), now=now)


def _save(state):
    with _LOCK:
        path = _state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            payload = json.dumps(state, ensure_ascii=False, indent=1)
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            try:
                st = path.stat()
                sig = (round(st.st_mtime, 4), st.st_size)
            except OSError:
                sig = None
            _CACHE.update({"path": str(path), "sig": sig, "data": state})
            return True
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            return False


def _reset_cache():
    with _LOCK:
        _CACHE.update({"path": None, "sig": None, "data": None})


def _decay_to(state, target_ts):
    ts = max(float(state.get("at") or target_ts), float(target_ts))
    elapsed = max(0.0, ts - float(state.get("at") or ts))
    if elapsed > 0:
        for dim in DIMENSIONS:
            base = BASELINE[dim]
            cur = float(state.get(dim, base))
            state[dim] = _clamp(dim, base + (cur - base) * math.exp(-elapsed / TAU_SECONDS[dim]))
    state["at"] = ts
    day = _day_key(ts)
    if state["outreach_log"]["day"] != day:
        state["outreach_log"]["day"] = day
        state["outreach_log"]["count"] = 0
    return state


def _is_indirect_quote(text):
    try:
        return bool(_ec._indirect({}, str(text or "")))
    except Exception:
        t = str(text or "")
        return any(m in t for m in ('"', "'", "“", "”", "「", "」", "他说", "她说", "引用"))


def _trigger_id(seed_parts):
    joined = "|".join(str(x or "") for x in seed_parts)
    return "aff_" + hashlib.sha1(joined.encode("utf-8")).hexdigest()[:12]


def _classify_message(text, *, addressed_to_self=False, is_master=False, speaker_nick=""):
    body = str(text or "").strip()
    if not body:
        return None
    if _is_indirect_quote(body):
        # Quoted/roleplay text must not provoke false anger or false praise.
        return None

    direct = bool(addressed_to_self)
    # Distress check takes priority when user is hurting directly/privately.
    if direct and any(w in body for w in _DISTRESS_WORDS):
        if not ("痛苦面具" in body and len(body) < 16):
            return {
                "mood": "concerned",
                "intensity": 0.55,
                "delta": {"valence": -0.06, "arousal": 0.08, "warmth": 0.22, "irritation": -0.35},
                "summary": "对方状态不太好，在说难受的事",
            }

    if direct:
        if any(w in body for w in _STRONG_ANGER_WORDS):
            mood = "sulking" if is_master else "angry"
            return {
                "mood": mood,
                "intensity": 0.85,
                "delta": {"valence": -0.45, "arousal": 0.28, "warmth": -0.18 if not is_master else -0.08, "irritation": 0.52},
                "summary": "被%s直接呛/骂了一句" % (speaker_nick or ("主人" if is_master else "人")),
            }
        if is_master and any(w in body for w in _SULK_DISMISS_WORDS):
            return {
                "mood": "sulking",
                "intensity": 0.65,
                "delta": {"valence": -0.28, "arousal": 0.14, "warmth": -0.06, "irritation": 0.32},
                "summary": "觉得主人态度冷淡、有点小委屈",
            }
        if any(w in body for w in _ANNOY_TEASE_WORDS):
            mood = "sulking" if is_master and any(w in body for w in ("不理", "算了", "嫌弃")) else "annoyed"
            return {
                "mood": mood,
                "intensity": 0.60,
                "delta": {"valence": -0.26, "arousal": 0.18, "warmth": -0.08, "irritation": 0.34},
                "summary": "被%s调侃/嫌弃了" % (speaker_nick or ("主人" if is_master else "群友")),
            }
        if any(w in body for w in _SHY_AFFECTION_WORDS):
            return {
                "mood": "shy",
                "intensity": 0.72,
                "delta": {"valence": 0.34, "arousal": 0.20, "warmth": 0.34, "irritation": -0.24},
                "summary": "被%s夸/亲近了一下，有点害羞" % (speaker_nick or ("主人" if is_master else "群友")),
            }
        if any(w in body for w in _EXCITE_WORDS) and (any(w in body for w in _PRAISE_JOY_WORDS) or "!" in body or "！" in body):
            return {
                "mood": "excited",
                "intensity": 0.70,
                "delta": {"valence": 0.34, "arousal": 0.28, "warmth": 0.24, "irritation": -0.20},
                "summary": "遇到开心的事，聊得很起劲",
            }
        if any(w in body for w in _PRAISE_JOY_WORDS):
            return {
                "mood": "happy",
                "intensity": 0.62,
                "delta": {"valence": 0.28, "arousal": 0.18, "warmth": 0.22, "irritation": -0.18},
                "summary": "被%s夸奖/道谢了，心情不错" % (speaker_nick or ("主人" if is_master else "群友")),
            }
        if is_master and len(body) >= 4:
            # Mild positive warmth from normal Master conversation.
            return {
                "mood": "happy",
                "intensity": 0.22,
                "delta": {"valence": 0.08, "arousal": 0.06, "warmth": 0.09, "irritation": -0.06},
                "summary": "和主人正常聊天",
            }
        # Normal directed interaction activates slightly.
        return {
            "mood": "calm",
            "intensity": 0.12,
            "delta": {"valence": 0.02, "arousal": 0.05, "warmth": 0.03, "irritation": 0.0},
            "summary": "",
        }

    # Ambient group banter: gentle liveliness nudge without false mood swings.
    if any(w in body for w in _LIVELY_BANTER_WORDS):
        return {
            "mood": "calm",
            "intensity": 0.10,
            "delta": {"valence": 0.03, "arousal": 0.05, "warmth": 0.02, "irritation": 0.0},
            "summary": "",
        }
    return None


def on_message(
    text,
    *,
    session="",
    speaker_id="",
    speaker_nick="",
    addressed_to_self=False,
    is_master=False,
    event_id="",
    now=None,
):
    """Ingest a real observed message and update persisted emotional state."""
    ts = _now_ts(now)
    cue = _classify_message(
        text,
        addressed_to_self=addressed_to_self,
        is_master=is_master,
        speaker_nick=speaker_nick,
    )
    if not cue:
        return None
    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        delta = cue["delta"]
        for dim in DIMENSIONS:
            state[dim] = _clamp(dim, state[dim] + float(delta.get(dim, 0.0)))
        if cue["summary"] and cue["intensity"] >= 0.40:
            tid = _trigger_id((round(ts, 1), session, speaker_id, event_id, cue["mood"], str(text or "")[:24]))
            if not any(t.get("id") == tid for t in state["recent_triggers"]):
                state["recent_triggers"].append({
                    "id": tid,
                    "ts": ts,
                    "kind": "message",
                    "mood": cue["mood"],
                    "intensity": float(cue["intensity"]),
                    "delta": dict(delta),
                    "session": str(session or ""),
                    "speaker_id": str(speaker_id or ""),
                    "speaker_nick": str(speaker_nick or ""),
                    "is_master": bool(is_master),
                    "summary": cue["summary"],
                    "text_excerpt": str(text or "").strip()[:80],
                    "event_id": str(event_id or ""),
                })
                state["recent_triggers"] = state["recent_triggers"][-_MAX_TRIGGERS:]
        if speaker_id and addressed_to_self:
            uid = str(speaker_id).strip()
            pp_map = state.setdefault("per_person", {})
            prev = pp_map.get(uid) or {
                "at": ts, "valence": 0.0, "arousal": BASELINE["arousal"],
                "warmth": 0.0, "irritation": 0.0, "mood": "calm",
                "intensity": 0.0, "summary": "", "event_id": "",
            }
            dt_p = max(0.0, ts - float(prev.get("at") or ts))
            decay_p = math.exp(-dt_p / 5400.0) if dt_p > 0 else 1.0
            p_row = {
                "at": ts,
                "valence": _clamp("valence", float(prev.get("valence", 0.0)) * decay_p + float(delta.get("valence", 0.0))),
                "arousal": _clamp("arousal", BASELINE["arousal"] + (float(prev.get("arousal", BASELINE["arousal"])) - BASELINE["arousal"]) * decay_p + float(delta.get("arousal", 0.0))),
                "warmth": _clamp("warmth", float(prev.get("warmth", 0.0)) * decay_p + float(delta.get("warmth", 0.0))),
                "irritation": _clamp("irritation", float(prev.get("irritation", 0.0)) * decay_p + float(delta.get("irritation", 0.0))),
            }
            p_trig = {"mood": cue["mood"], "ts": ts}
            p_mood, p_int = _derive_mood(p_row, p_trig)
            if p_mood == "calm" and cue["intensity"] >= 0.40:
                p_mood, p_int = cue["mood"], float(cue["intensity"])
            p_row.update({
                "mood": p_mood,
                "intensity": round(float(p_int), 3),
                "summary": cue["summary"] or str(prev.get("summary") or ""),
                "event_id": str(event_id or prev.get("event_id") or ""),
            })
            pp_map[uid] = p_row
            if len(pp_map) > 40:
                oldest = sorted(pp_map.items(), key=lambda kv: float((kv[1] or {}).get("at") or 0.0))
                for old_k, _ in oldest[:len(pp_map) - 40]:
                    pp_map.pop(old_k, None)
        _save(state)
        return state


def on_tool_result(tool, ok, *, summary="", event_id="", now=None):
    """Update mild control/frustration state from a real tool execution."""
    ts = _now_ts(now)
    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        if ok:
            state["valence"] = _clamp("valence", state["valence"] + 0.04)
            state["arousal"] = _clamp("arousal", state["arousal"] + 0.04)
            state["irritation"] = _clamp("irritation", state["irritation"] - 0.03)
        else:
            state["valence"] = _clamp("valence", state["valence"] - 0.02)
            state["irritation"] = _clamp("irritation", state["irritation"] + 0.03)
            state["arousal"] = _clamp("arousal", state["arousal"] + 0.04)
            if summary:
                tid = _trigger_id((round(ts, 1), "tool", tool, event_id))
                if not any(t.get("id") == tid for t in state["recent_triggers"]):
                    state["recent_triggers"].append({
                        "id": tid,
                        "ts": ts,
                        "kind": "tool_failure",
                        "mood": "annoyed",
                        "intensity": 0.25,
                        "delta": {"valence": -0.02, "irritation": 0.03},
                        "session": "",
                        "speaker_id": "",
                        "speaker_nick": "",
                        "is_master": False,
                        "summary": f"查东西（{tool}）没顺手：{str(summary)[:32]}",
                        "text_excerpt": str(summary)[:60],
                        "event_id": str(event_id or ""),
                    })
                    state["recent_triggers"] = state["recent_triggers"][-_MAX_TRIGGERS:]
        _save(state)
        return state


def _sync_valence_candidates(state, now_ts):
    """Read-only ingest of newly annotated high-confidence valence candidates."""
    vc_path = _persona_dir() / "valence_candidates.db"
    if not vc_path.is_file():
        return False
    last_at = float(state.get("last_candidate_at") or 0.0)
    max_seen = last_at
    changed = False
    try:
        uri = vc_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.05)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            rows = conn.execute(
                "SELECT event_id, at, session, text, stance, confidence "
                "FROM candidate WHERE state='done' AND stance IN ('praise','rebuke') "
                "AND confidence >= 0.8 AND at > ? ORDER BY at ASC LIMIT 8",
                (last_at,),
            ).fetchall()
    except Exception:
        return False

    for r in rows:
        ev_at = float(r["at"] or 0.0)
        if ev_at > max_seen:
            max_seen = ev_at
        # Ignore stale historical candidates older than 3 hours
        if now_ts - ev_at > 3 * 3600:
            continue
        eid = str(r["event_id"] or "")
        if any(t.get("event_id") == eid for t in state["recent_triggers"]):
            continue
        if r["stance"] == "praise":
            delta = {"valence": 0.22, "arousal": 0.14, "warmth": 0.20, "irritation": -0.15}
            mood = "happy"
            summary = "刚才被人认真夸了一下"
            intensity = 0.55
        else:
            delta = {"valence": -0.24, "arousal": 0.16, "warmth": -0.08, "irritation": 0.30}
            mood = "annoyed"
            summary = "刚才被人说了两句重话"
            intensity = 0.58
        for dim in DIMENSIONS:
            state[dim] = _clamp(dim, state[dim] + float(delta.get(dim, 0.0)))
        state["recent_triggers"].append({
            "id": _trigger_id(("cand", eid)),
            "ts": ev_at,
            "kind": "candidate_" + str(r["stance"]),
            "mood": mood,
            "intensity": intensity,
            "delta": delta,
            "session": str(r["session"] or ""),
            "speaker_id": "",
            "speaker_nick": "",
            "is_master": False,
            "summary": summary,
            "text_excerpt": str(r["text"] or "")[:80],
            "event_id": eid,
        })
        state["recent_triggers"] = state["recent_triggers"][-_MAX_TRIGGERS:]
        changed = True
    if max_seen > last_at:
        state["last_candidate_at"] = max_seen
        changed = True
    return changed


def _derive_mood(state, recent_trigger):
    valence = float(state["valence"])
    arousal = float(state["arousal"])
    warmth = float(state["warmth"])
    irritation = float(state["irritation"])

    # Recent acute trigger guides nuanced mood within its decay window (45 min)
    if recent_trigger and recent_trigger.get("mood") == "concerned":
        if float(state["at"]) - float(recent_trigger.get("ts") or state["at"]) <= 1800 or irritation < 0.2:
            return "concerned", min(1.0, max(0.35, warmth))

    if irritation >= 0.45:
        if recent_trigger and recent_trigger.get("mood") == "sulking":
            return "sulking", min(1.0, irritation)
        return "angry", min(1.0, irritation)
    if irritation >= 0.22:
        if recent_trigger and recent_trigger.get("mood") == "sulking":
            return "sulking", min(1.0, irritation + 0.15)
        return "annoyed", min(1.0, irritation + 0.12)
    if valence <= -0.22:
        return "sulking", min(1.0, abs(valence))

    if recent_trigger and recent_trigger.get("mood") == "shy" and warmth >= 0.25 and valence >= 0.18:
        return "shy", min(1.0, max(valence, warmth))
    if valence >= 0.42 or (valence >= 0.25 and arousal >= 0.52):
        return "excited", min(1.0, (valence + max(0.0, arousal - 0.30)) * 0.9)
    if valence >= 0.18 or warmth >= 0.30:
        return "happy", min(1.0, max(valence, warmth * 0.85))
    return "calm", 0.0


def current_affect(now=None, scope=None, *, sync_candidates=True):
    """Return decayed current affect blended with read-only shadow baseline."""
    ts = _now_ts(now)
    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        if sync_candidates and _sync_valence_candidates(state, ts):
            _save(state)

    control = 0.55
    try:
        import emotion_shadow
        shadow_st, _ = emotion_shadow.live_state(now=ts)
        if isinstance(shadow_st, dict):
            control = float(shadow_st.get("control", 0.55))
            # Mild blend from shadow kernel valence/arousal if significant
            sv = float(shadow_st.get("valence", 0.0))
            sa = float(shadow_st.get("arousal", 0.25))
            val = _clamp("valence", state["valence"] + sv * 0.35)
            aro = _clamp("arousal", max(state["arousal"], sa))
        else:
            val = state["valence"]
            aro = state["arousal"]
    except Exception:
        val = state["valence"]
        aro = state["arousal"]

    effective = dict(state, valence=val, arousal=aro)

    # Pick most relevant recent trigger (within 90 min), favoring matching scope
    cutoff = ts - 5400
    fresh_triggers = [t for t in state["recent_triggers"] if float(t.get("ts") or 0) >= cutoff]
    trigger = None
    if scope and fresh_triggers:
        for t in reversed(fresh_triggers):
            if str(t.get("session") or "") == str(scope):
                trigger = t
                break
    if trigger is None and fresh_triggers:
        trigger = fresh_triggers[-1]

    mood, intensity = _derive_mood(effective, trigger)
    if mood == "concerned" and trigger:
        # Use supplied `now` timestamp cleanly when testing with synthetic clocks
        age = ts - float(trigger.get("ts") or ts)
        if age > 1200:
            mood, intensity = ("calm", 0.0) if val < 0.18 else ("happy", val)

    ev_ids = []
    if trigger and trigger.get("event_id"):
        ev_ids.append(str(trigger["event_id"]))

    return {
        "mood": mood,
        "intensity": round(float(intensity), 3),
        "valence": round(float(val), 4),
        "arousal": round(float(aro), 4),
        "control": round(float(control), 4),
        "warmth": round(float(state["warmth"]), 4),
        "irritation": round(float(state["irritation"]), 4),
        "trigger": trigger,
        "evidence_ids": ev_ids,
        "plan_mood": _PLAN_MOOD_MAP.get(mood, "calm"),
    }


def render_tone_snippet(affect=None, base_descriptors=None):
    """Build a concise, natural, bounded (< 140 chars) emotional style cue."""
    aff = affect if isinstance(affect, dict) else current_affect()
    mood = str(aff.get("mood") or "calm")
    intensity = float(aff.get("intensity") or 0.0)
    snippet = _TONE_SNIPPETS.get(mood) if intensity >= 0.25 else ""
    if not snippet:
        return ""
    if (
        isinstance(base_descriptors, dict)
        and base_descriptors.get("valence") == "high"
        and "口吻温和" not in snippet
        and mood in ("happy", "excited", "shy")
    ):
        snippet = "口吻温和，" + snippet
    trig = aff.get("trigger") or {}
    summary = str(trig.get("summary") or "").strip()
    if summary and len(summary) <= 18 and mood in ("angry", "annoyed", "sulking", "shy", "happy", "excited"):
        combined = f"{snippet}（{summary}）"
        if len(combined) <= 95:
            return combined
    return snippet[:95]


def pending_outreach_impulse(
    now=None,
    *,
    master_ids=(),
    friends=(),
    scores=None,
    recent_group_speakers=None,
):
    """Decide if live emotion state motivates a proactive private outreach."""
    if os.getenv("EMOTION_PROACTIVE_ENABLED", "1").strip().lower() in ("0", "off", "false"):
        return None
    ts = _now_ts(now)
    hour = _hk_hour(ts)
    start_h = int(os.getenv("PROACTIVE_DM_START_HOUR", "9"))
    end_h = int(os.getenv("PROACTIVE_DM_END_HOUR", "23"))
    if not (start_h <= hour < end_h):
        return None

    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        log = state["outreach_log"]
        max_per_day = int(os.getenv("EMOTION_PROACTIVE_MAX_PER_DAY", "3"))
        if int(log.get("count") or 0) >= max_per_day:
            return None
        cooldown = float(os.getenv("EMOTION_PROACTIVE_COOLDOWN_SECONDS", "5400"))
        last_any = float(log.get("last_ts") or 0.0)
        if last_any and (ts - last_any) < cooldown:
            return None

    aff = current_affect(now=ts, sync_candidates=True)
    mood = aff["mood"]
    intensity = float(aff["intensity"] or 0.0)
    consumed = set(log.get("consumed_triggers") or [])
    per_target = log.get("per_target") or {}
    master_list = [str(x).strip() for x in (master_ids or ()) if str(x).strip()]
    friend_set = {str(x).strip() for x in (friends or ()) if str(x).strip()}
    score_map = {str(k): float(v or 0) for k, v in (scores or {}).items()}

    master_cd = float(os.getenv("EMOTION_PROACTIVE_MASTER_COOLDOWN", "14400"))
    friend_cd = float(os.getenv("EMOTION_PROACTIVE_FRIEND_COOLDOWN", "28800"))
    vent_min_lag = float(os.getenv("EMOTION_PROACTIVE_VENT_LAG_SECONDS", "60"))
    friend_min_lag = float(os.getenv("EMOTION_PROACTIVE_FRIEND_LAG_SECONDS", "600"))

    # Scan unconsumed triggers from newest to oldest (within last 2 hours)
    for trig in reversed(state["recent_triggers"]):
        tid = str(trig.get("id") or "")
        if not tid or tid in consumed:
            continue
        t_ts = float(trig.get("ts") or 0.0)
        age = ts - t_ts
        if age < 0 or age > 7200:
            continue
        t_mood = str(trig.get("mood") or "calm")
        t_int = float(trig.get("intensity") or 0.0)
        if t_int < 0.45 or t_mood == "concerned":
            continue
        spk = str(trig.get("speaker_id") or "")
        sess = str(trig.get("session") or "")
        ev_ids = [str(trig["event_id"])] if trig.get("event_id") else []

        # Case 1: Vent or share excitement with Master after a group moment (or sulk/reconcile)
        if master_list and sess.startswith("group:") and t_mood in ("angry", "annoyed", "sulking", "excited", "happy", "shy"):
            if age >= vent_min_lag:
                m_uid = master_list[0]
                last_m = float(per_target.get(m_uid) or 0.0)
                if not last_m or (ts - last_m) >= master_cd:
                    reason = (
                        f"群里{trig.get('summary') or '出了点状况'}，想找主人念叨吐槽两句"
                        if t_mood in ("angry", "annoyed", "sulking")
                        else f"群里{trig.get('summary') or '气氛很好'}，心情好想找主人分享一下"
                    )
                    return {
                        "impulse_id": tid,
                        "channel": "private",
                        "target_uid": m_uid,
                        "is_master": True,
                        "mood": t_mood,
                        "intensity": t_int,
                        "reason": reason,
                        "trigger_summary": str(trig.get("summary") or ""),
                        "text_excerpt": str(trig.get("text_excerpt") or ""),
                        "evidence_ids": ev_ids,
                    }

        # Case 2: Follow-up / tease with a close friend (affection >= 15 and in friends list)
        if spk and spk not in master_list and spk in friend_set and score_map.get(spk, -999) >= 15:
            if age >= friend_min_lag:
                last_f = float(per_target.get(spk) or 0.0)
                if not last_f or (ts - last_f) >= friend_cd:
                    reason = (
                        f"之前群里被对方{trig.get('summary') or '逗了一下'}，有点不甘心想私下回敬两句"
                        if t_mood in ("angry", "annoyed", "sulking")
                        else f"之前聊得挺开心（{trig.get('summary') or '心情不错'}），顺势私下找他接一句"
                    )
                    return {
                        "impulse_id": tid,
                        "channel": "private",
                        "target_uid": spk,
                        "is_master": False,
                        "mood": t_mood,
                        "intensity": t_int,
                        "reason": reason,
                        "trigger_summary": str(trig.get("summary") or ""),
                        "text_excerpt": str(trig.get("text_excerpt") or ""),
                        "evidence_ids": ev_ids,
                    }

    # Case 3: Warm check-in with Master when affection/warmth or joy is buoyant and silent >= 4h
    if master_list and mood in ("happy", "excited", "shy", "sulking") and intensity >= 0.25:
        m_uid = master_list[0]
        last_m = float(per_target.get(m_uid) or 0.0)
        checkin_cd = float(os.getenv("EMOTION_PROACTIVE_CHECKIN_COOLDOWN", "21600"))
        if not last_m or (ts - last_m) >= checkin_cd:
            return {
                "impulse_id": f"warm_{_day_key(ts)}_{hour}",
                "channel": "private",
                "target_uid": m_uid,
                "is_master": True,
                "mood": mood,
                "intensity": intensity,
                "reason": "心里惦记着主人，想自然打个招呼问问近况",
                "trigger_summary": (aff.get("trigger") or {}).get("summary") or "",
                "text_excerpt": "",
                "evidence_ids": aff.get("evidence_ids") or [],
            }

    return None


def mark_outreach_sent(impulse_id, target_uid, now=None):
    """Record a delivered emotion-driven outreach so it never fires again."""
    ts = _now_ts(now)
    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        log = state["outreach_log"]
        log["count"] = int(log.get("count") or 0) + 1
        log["last_ts"] = ts
        if target_uid:
            log.setdefault("per_target", {})[str(target_uid)] = ts
        if impulse_id:
            ct = log.setdefault("consumed_triggers", [])
            if str(impulse_id) not in ct:
                ct.append(str(impulse_id))
            log["consumed_triggers"] = ct[-_MAX_CONSUMED:]
        return _save(state)


def mark_outreach_declined(impulse_id, now=None):
    """Consume a trigger when the bot decides to stay silent ([[不说]])."""
    ts = _now_ts(now)
    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        if impulse_id:
            ct = state["outreach_log"].setdefault("consumed_triggers", [])
            if str(impulse_id) not in ct:
                ct.append(str(impulse_id))
            state["outreach_log"]["consumed_triggers"] = ct[-_MAX_CONSUMED:]
        return _save(state)


def mark_target_contacted(uid, now=None):
    """Sync natural conversation timestamps so check-ins do not overlap live chats."""
    if not uid:
        return False
    ts = _now_ts(now)
    with _LOCK:
        state = _load(now=ts)
        _decay_to(state, ts)
        pt = state["outreach_log"].setdefault("per_target", {})
        pt[str(uid)] = max(float(pt.get(str(uid)) or 0.0), ts)
        return _save(state)


def relational_attitude_hint(speaker_id, speaker_nick="", *, is_master=False, now=None):
    """Combine long-term affection tier + short-term per-person emotion without raw scores."""
    uid = str(speaker_id or "").strip()
    if not uid:
        return ""
    ts = _now_ts(now)
    who = ("「%s」" % str(speaker_nick).strip()) if str(speaker_nick or "").strip() else ("主人" if is_master else "这个人")

    tier = "normal"
    try:
        import affection
        sc = affection.get(uid)
        tier = affection.tier(sc)
    except Exception:
        tier = "normal"

    p_mood, p_int = "calm", 0.0
    with _LOCK:
        state = _load(now=ts)
        row = (state.get("per_person") or {}).get(uid)
        if isinstance(row, dict):
            dt = max(0.0, ts - float(row.get("at") or ts))
            decay = math.exp(-dt / 5400.0) if dt > 0 else 1.0
            decayed = {
                "at": ts,
                "valence": _clamp("valence", float(row.get("valence", 0.0)) * decay),
                "arousal": _clamp("arousal", BASELINE["arousal"] + (float(row.get("arousal", BASELINE["arousal"])) - BASELINE["arousal"]) * decay),
                "warmth": _clamp("warmth", float(row.get("warmth", 0.0)) * decay),
                "irritation": _clamp("irritation", float(row.get("irritation", 0.0)) * decay),
            }
            p_mood, p_int = _derive_mood(decayed, {"mood": row.get("mood"), "ts": float(row.get("at") or ts)})
            if p_int < 0.25:
                p_mood = "calm"

    if p_mood in ("angry", "annoyed", "sulking"):
        if tier in ("hostile", "cold"):
            return f"你对{who}平时就不太耐烦，刚才又刚被惹到，说话直接冷淡带刺，懒得客套。"
        if is_master or tier == "close":
            return f"你跟{who}明明很亲，这会儿却被他弄得有点小脾气或委屈，嘴上别扭带刺但心里还是在意。"
        return f"刚才刚被{who}呛到或逗过头，对他还带着点不爽，直接吐槽或顶一句，别憋着当老好人。"
    if p_mood in ("shy", "excited", "happy"):
        if is_master or tier in ("close", "warm"):
            return f"你跟{who}原本就熟稔亲近，刚才又被逗得心里美滋滋的，说话松弛轻快，带点藏不住的小得意和嘴硬。"
        return f"刚才和{who}聊得挺合拍，心情不错，语气可以轻快活跃一点。"
    if tier == "hostile":
        return f"你平时挺烦{who}的，回话简短带刺、没啥耐心，真有正事也不耽误，但嘴上不饶人。"
    if tier == "cold":
        return f"你对{who}印象一般、有点没耐心，说话干脆些，懒得多寒暄。"
    if tier == "close" and not is_master:
        return f"你跟{who}处得很熟很亲近，可以自然开玩笑、偶尔护短或说句软话。"
    if tier == "warm":
        return f"你对{who}印象挺顺眼的，正常朋友接话，愿意多搭两句。"
    return ""
