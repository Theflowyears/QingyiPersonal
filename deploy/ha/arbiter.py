"""AU Independent HA Arbiter: 3-node quorum state machine & loopback HTTP API."""
import argparse
import copy
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_common  # noqa: E402

_STATE_LOCK = threading.Lock()
_NONCE_CACHE = {}


def state_file_path():
    return os.getenv("HA_STATE_FILE", "/opt/qingyi-ha/state.json")


def load_arbiter_cfg():
    preview = ha_common.parse_bool(ha_common.get_cfg("HA_PREVIEW_ONLY", "0"))
    return {
        "ARBITER_HOST": ha_common.get_cfg("ARBITER_BIND", "127.0.0.1"),
        "ARBITER_PORT": int(ha_common.get_cfg("ARBITER_PORT", "18443")),
        "HA_SHARED_SECRET": ha_common.get_cfg("HA_SHARED_SECRET", ""),
        "HK_PROBE_URL": ha_common.get_cfg("HK_PROBE_URL", ""),
        "STANDBY_WEB_URL": ha_common.get_cfg("STANDBY_WEB_URL", ""),
        "FAILOVER_GRACE_SEC": float(ha_common.get("FAILOVER_GRACE_SEC", "180") if isinstance(ha_common, dict) else ha_common.get_cfg("FAILOVER_GRACE_SEC", "180")),
        "PROBE_FAIL_THRESHOLD": int(ha_common.get_cfg("PROBE_FAIL_THRESHOLD", "3")),
        "HEARTBEAT_STALE_SEC": float(ha_common.get_cfg("HEARTBEAT_STALE_SEC", "90")),
        "AUTO_FAILOVER": not preview and ha_common.parse_bool(ha_common.get_cfg("AUTO_FAILOVER", "1")),
        "PREVIEW_ONLY": preview,
        "SMTP": {
            "to": ha_common.get_cfg("WATCHDOG_EMAIL_TO", ""),
            "host": ha_common.get_cfg("WATCHDOG_SMTP_HOST", ""),
            "port": ha_common.get_cfg("WATCHDOG_SMTP_PORT", "465"),
            "user": ha_common.get_cfg("WATCHDOG_SMTP_USER", ""),
            "password": ha_common.get_cfg("WATCHDOG_SMTP_PASS", ""),
        },
    }


def default_state():
    return {
        "schema_version": 1,
        "owner": "hk",
        "state": "ACTIVE_HK",
        "epoch": 1,
        "maintenance": False,
        "suspect_since": 0.0,
        "failover_at": 0.0,
        "failover_reason": "",
        "recovery_notified": False,
        "hk": {
            "ts": 0.0,
            "qqbot_active": False,
            "napcat_up": False,
            "web_ok": False,
            "last_sync_ts": 0.0,
        },
        "us": {
            "ts": 0.0,
            "standby_ready": False,
            "hk_probe_ok": True,
            "qqbot_active": False,
            "sync_age_sec": -1,
            "sync_db_count": 0,
        },
        "au": {
            "last_probe_ts": 0.0,
            "hk_probe_ok": True,
            "hk_probe_status": 0,
            "au_probe_fails": 0,
            "last_error": "",
        },
    }


def _hk_alive(state, now, stale_sec):
    hk = state.get("hk") or {}
    ts = float(hk.get("ts") or 0.0)
    if ts <= 0 or (now - ts) > stale_sec:
        return False
    return bool(hk.get("qqbot_active"))


def evaluate_state(state, now=None, cfg=None):
    """Run deterministic 3-node quorum state evaluation on `state` in place."""
    now = float(time.time() if now is None else now)
    cfg = cfg or load_arbiter_cfg()
    stale_sec = float(cfg.get("HEARTBEAT_STALE_SEC", 90.0))
    grace_sec = float(cfg.get("FAILOVER_GRACE_SEC", 180.0))
    fail_thresh = int(cfg.get("PROBE_FAIL_THRESHOLD", 3))
    auto_on = bool(cfg.get("AUTO_FAILOVER", True))

    events = []
    hk = state.setdefault("hk", {})
    us = state.setdefault("us", {})
    au = state.setdefault("au", {})

    hk_fresh = _hk_alive(state, now, stale_sec)
    au_ok = bool(au.get("hk_probe_ok", True))
    au_fails = int(au.get("au_probe_fails") or 0)
    us_ts = float(us.get("ts") or 0.0)
    us_fresh = us_ts > 0 and (now - us_ts) <= stale_sec

    if state.get("owner") == "hk":
        if state.get("maintenance") or not auto_on:
            state["state"] = "ACTIVE_HK"
            state["suspect_since"] = 0.0
            return state, events

        if hk_fresh or au_ok:
            state["state"] = "ACTIVE_HK"
            state["suspect_since"] = 0.0
            return state, events

        # Both HK telemetry failed/stale AND AU active HTTPS probe failed
        if au_fails >= 1:
            if float(state.get("suspect_since") or 0.0) <= 0.0:
                state["suspect_since"] = now
            state["state"] = "SUSPECT_HK"

            suspected_for = now - float(state["suspect_since"])
            quorum_fail = (
                suspected_for >= grace_sec
                and au_fails >= fail_thresh
                and us_fresh
                and bool(us.get("standby_ready"))
                and (us.get("hk_probe_ok") is False)
            )
            if quorum_fail:
                reason = (
                    "三节点确认失联：港机心跳超时/异常 + 澳机连续 %d 次 HTTPS 探活失败"
                    " + 美机探测不可达，持续 %.0fs >= 宽限 %.0fs"
                    % (au_fails, suspected_for, grace_sec)
                )
                state["owner"] = "us"
                state["state"] = "ACTIVE_US"
                state["epoch"] = int(state.get("epoch") or 1) + 1
                state["failover_at"] = now
                state["failover_reason"] = reason
                state["recovery_notified"] = False
                events.append({"type": "failover_to_us", "reason": reason})
    else:
        state["state"] = "ACTIVE_US"
        if hk_fresh and not state.get("recovery_notified"):
            state["recovery_notified"] = True
            events.append({
                "type": "hk_recovered_fenced",
                "reason": "香港主节点已恢复上线，当前业务权仍归属美机且已自动下发 fence_hk 防止双活脑裂，请按需执行受控切回。",
            })

    return state, events


def directive_for(role, state):
    """Compute signed directive returned to HK or US heartbeat callers."""
    r = str(role or "").lower().strip()
    owner = str(state.get("owner") or "hk")
    epoch = int(state.get("epoch") or 1)
    if r == "hk":
        action = "fence_hk" if owner == "us" else "stay_primary"
    elif r == "us":
        if owner == "us":
            us_active = bool((state.get("us") or {}).get("qqbot_active"))
            action = "stay_primary" if us_active else "promote"
        else:
            action = "standby"
    else:
        action = "noop"
    return {
        "action": action,
        "owner": owner,
        "state": state.get("state"),
        "epoch": epoch,
        "reason": state.get("failover_reason") or "",
        "simulated": False,
    }


def _emit_events(events, state, cfg):
    smtp_cfg = cfg.get("SMTP") or {}
    standby_url = cfg.get("STANDBY_WEB_URL") or "https://<US_HOST>:9443/admin/login"
    for ev in events:
        etype = ev.get("type")
        reason = ev.get("reason") or ""
        if etype == "failover_to_us":
            subj = "[Qingyi HA 告警] 港机失联，仲裁节点已将清漪自动切换至美机运行"
            body = (
                "时间: %s\n仲裁状态: ACTIVE_US (epoch=%s)\n触发原因: %s\n\n"
                "美机正在拉起清漪主程序（Web/PWA 直连频道会率先恢复在线）以及 NapCat 容器。\n"
                "备用管理台/直连入口: %s\n"
                "如 QQ 登录态需要重新验证，美机将在 20~40 秒内发送附带二维码 PNG 的扫码提醒邮件。"
                % (time.strftime("%Y-%m-%d %H:%M:%S %Z"), state.get("epoch"), reason, standby_url)
            )
            ha_common.send_ha_email(smtp_cfg, subj, body)
        elif etype == "hk_recovered_fenced":
            subj = "[Qingyi HA 通知] 港机已恢复联网并已自动隔离（防脑裂），当前仍由美机主跑"
            body = (
                "时间: %s\n详情: %s\n\n"
                "如需切回香港主节点，请先确认需要保留的数据后，通过运维 CLI 执行 `failback-hk`。"
                % (time.strftime("%Y-%m-%d %H:%M:%S %Z"), reason)
            )
            ha_common.send_ha_email(smtp_cfg, subj, body)


def simulate_failover_cycle(live_state, cfg=None):
    """Run a non-mutating simulation against a deep copy of live_state."""
    cfg = copy.deepcopy(cfg or load_arbiter_cfg())
    cfg["AUTO_FAILOVER"] = True
    sim = copy.deepcopy(live_state)
    sim["owner"] = "hk"
    sim["state"] = "ACTIVE_HK"
    sim["maintenance"] = False
    sim["suspect_since"] = 0.0
    sim["recovery_notified"] = False

    base_t = float(time.time())
    grace = float(cfg.get("FAILOVER_GRACE_SEC", 180.0))
    thresh = int(cfg.get("PROBE_FAIL_THRESHOLD", 3))
    steps = []

    # Step 1: initial healthy baseline
    sim["hk"] = {**sim.get("hk", {}), "ts": base_t, "qqbot_active": True, "web_ok": True}
    sim["us"] = {**sim.get("us", {}), "ts": base_t, "standby_ready": True, "hk_probe_ok": True, "qqbot_active": False}
    sim["au"] = {**sim.get("au", {}), "last_probe_ts": base_t, "hk_probe_ok": True, "au_probe_fails": 0}
    evaluate_state(sim, now=base_t, cfg=cfg)
    steps.append({"step": "1_baseline", "state": sim["state"], "owner": sim["owner"],
                  "hk_dir": directive_for("hk", sim)["action"], "us_dir": directive_for("us", sim)["action"]})

    # Step 2: HK stops reporting + AU first probe failure -> SUSPECT_HK (no premature promotion)
    t2 = base_t + float(cfg.get("HEARTBEAT_STALE_SEC", 90.0)) + 15.0
    sim["au"].update({"last_probe_ts": t2, "hk_probe_ok": False, "au_probe_fails": 1})
    sim["us"].update({"ts": t2, "standby_ready": True, "hk_probe_ok": False})
    evaluate_state(sim, now=t2, cfg=cfg)
    steps.append({"step": "2_suspect", "state": sim["state"], "owner": sim["owner"],
                  "hk_dir": directive_for("hk", sim)["action"], "us_dir": directive_for("us", sim)["action"]})

    # Step 3: After grace + probe threshold + US confirmation -> ACTIVE_US + promote
    t3 = t2 + grace + 5.0
    sim["au"].update({"last_probe_ts": t3, "hk_probe_ok": False, "au_probe_fails": max(thresh, 3)})
    sim["us"].update({"ts": t3, "standby_ready": True, "hk_probe_ok": False, "qqbot_active": False})
    _, ev3 = evaluate_state(sim, now=t3, cfg=cfg)
    steps.append({"step": "3_failover", "state": sim["state"], "owner": sim["owner"],
                  "events": [e["type"] for e in ev3],
                  "hk_dir": directive_for("hk", sim)["action"], "us_dir": directive_for("us", sim)["action"]})

    # Step 4: HK comes back later -> fence_hk prevents split-brain
    t4 = t3 + 60.0
    sim["hk"].update({"ts": t4, "qqbot_active": True, "web_ok": True})
    sim["us"].update({"ts": t4, "qqbot_active": True})
    _, ev4 = evaluate_state(sim, now=t4, cfg=cfg)
    steps.append({"step": "4_hk_recover_fenced", "state": sim["state"], "owner": sim["owner"],
                  "events": [e["type"] for e in ev4],
                  "hk_dir": directive_for("hk", sim)["action"], "us_dir": directive_for("us", sim)["action"]})

    ok = (
        steps[0]["state"] == "ACTIVE_HK"
        and steps[1]["state"] == "SUSPECT_HK"
        and steps[1]["us_dir"] == "standby"
        and steps[2]["state"] == "ACTIVE_US"
        and steps[2]["us_dir"] == "promote"
        and steps[3]["hk_dir"] == "fence_hk"
    )
    return {"ok": ok, "simulated": True, "mutated_live_state": False, "steps": steps}


def _load_state_unlocked():
    path = state_file_path()
    st = ha_common.read_json(path)
    base = default_state()
    if isinstance(st, dict):
        for k, v in st.items():
            if k in ("hk", "us", "au") and isinstance(v, dict):
                base[k].update(v)
            else:
                base[k] = v
    return base


def _probe_loop(stop_evt):
    while not stop_evt.is_set():
        cfg = load_arbiter_cfg()
        url = cfg.get("HK_PROBE_URL") or ""
        if url:
            res = ha_common.probe_https(url, timeout=8)
            now = time.time()
            events = []
            snap = None
            with _STATE_LOCK:
                st = _load_state_unlocked()
                au = st.setdefault("au", {})
                au["last_probe_ts"] = now
                au["hk_probe_ok"] = bool(res.get("ok"))
                au["hk_probe_status"] = int(res.get("status") or 0)
                au["last_error"] = str(res.get("error") or "")
                if res.get("ok"):
                    au["au_probe_fails"] = 0
                else:
                    au["au_probe_fails"] = int(au.get("au_probe_fails") or 0) + 1
                _, events = evaluate_state(st, now=now, cfg=cfg)
                ha_common.write_json_atomic(state_file_path(), st)
                snap = copy.deepcopy(st)
            if events:
                _emit_events(events, snap, cfg)
        stop_evt.wait(30.0)


def _json_response(handler, code, payload):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


class ArbiterHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _read_json(self):
        try:
            length = min(65536, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8", errors="replace") or "{}")

    def do_GET(self):
        if self.path == "/v1/status":
            with _STATE_LOCK:
                st = _load_state_unlocked()
                st["server_time"] = time.time()
                return _json_response(self, 200, {"ok": True, "state": st})
        return _json_response(self, 404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        cfg = load_arbiter_cfg()
        try:
            body = self._read_json()
        except Exception:
            return _json_response(self, 400, {"ok": False, "error": "invalid_json"})

        with _STATE_LOCK:
            ok, why = ha_common.verify_payload(
                cfg.get("HA_SHARED_SECRET"), body, nonce_cache=_NONCE_CACHE
            )
        if not ok:
            return _json_response(self, 403, {"ok": False, "error": why})
        payload = body.get("payload") or {}
        if not isinstance(payload, dict):
            return _json_response(self, 400, {"ok": False, "error": "invalid_payload"})
        sender = str(body.get("sender") or "").lower().strip()

        if self.path == "/v1/heartbeat":
            role = str(payload.get("role") or "").lower().strip()
            if role not in ("hk", "us"):
                return _json_response(self, 400, {"ok": False, "error": "invalid_role"})
            if sender and sender != role:
                return _json_response(self, 403, {"ok": False, "error": "sender_mismatch"})
            now = time.time()
            with _STATE_LOCK:
                st = _load_state_unlocked()
                node = st.setdefault(role, {})
                for k in ("qqbot_active", "napcat_up", "web_ok", "last_sync_ts",
                          "standby_ready", "hk_probe_ok", "sync_age_sec", "sync_db_count"):
                    if k in payload:
                        node[k] = payload[k]
                node["ts"] = now
                _, events = evaluate_state(st, now=now, cfg=cfg)
                ha_common.write_json_atomic(state_file_path(), st)
                directive = directive_for(role, st)
                if cfg.get("PREVIEW_ONLY"):
                    directive["simulated"] = True
                snap = copy.deepcopy(st)
            if events:
                _emit_events(events, snap, cfg)
            return _json_response(self, 200, {"ok": True, "directive": directive, "state": snap})

        if self.path == "/v1/simulate":
            with _STATE_LOCK:
                st = _load_state_unlocked()
            res = simulate_failover_cycle(st, cfg=cfg)
            return _json_response(self, 200, res)

        if self.path == "/v1/failback":
            if cfg.get("PREVIEW_ONLY"):
                return _json_response(self, 409, {"ok": False, "error": "preview_only"})
            now = time.time()
            with _STATE_LOCK:
                st = _load_state_unlocked()
                us_active = bool((st.get("us") or {}).get("qqbot_active"))
                if st.get("owner") == "us" and us_active and not ha_common.parse_bool(payload.get("us_stopped")):
                    return _json_response(self, 409, {"ok": False, "error": "us_still_active"})
                st["owner"] = "hk"
                st["state"] = "ACTIVE_HK"
                st["epoch"] = int(st.get("epoch") or 1) + 1
                st["suspect_since"] = 0.0
                st["failover_reason"] = ""
                st["recovery_notified"] = False
                st["failback_at"] = now
                if ha_common.parse_bool(payload.get("us_stopped")):
                    st.setdefault("us", {})["qqbot_active"] = False
                ha_common.write_json_atomic(state_file_path(), st)
                snap = copy.deepcopy(st)
            return _json_response(self, 200, {"ok": True, "state": snap})

        if self.path == "/v1/maintenance":
            flag = ha_common.parse_bool(payload.get("maintenance"), default=False)
            with _STATE_LOCK:
                st = _load_state_unlocked()
                st["maintenance"] = flag
                if flag:
                    st["suspect_since"] = 0.0
                    if st.get("owner") == "hk":
                        st["state"] = "ACTIVE_HK"
                ha_common.write_json_atomic(state_file_path(), st)
                snap = copy.deepcopy(st)
            return _json_response(self, 200, {"ok": True, "state": snap})

        return _json_response(self, 404, {"ok": False, "error": "not_found"})


def main():
    parser = argparse.ArgumentParser(description="Qingyi HA Arbiter")
    parser.add_argument("--bind", default="")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    cfg = load_arbiter_cfg()
    bind = args.bind or cfg["ARBITER_HOST"]
    port = args.port or cfg["ARBITER_PORT"]

    with _STATE_LOCK:
        st = _load_state_unlocked()
        ha_common.write_json_atomic(state_file_path(), st)

    stop_evt = threading.Event()
    t = threading.Thread(target=_probe_loop, args=(stop_evt,), daemon=True)
    t.start()
    srv = ThreadingHTTPServer((bind, int(port)), ArbiterHandler)
    print("[HA仲裁] 监听 %s:%d" % (bind, int(port)), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_evt.set()
        srv.server_close()


if __name__ == "__main__":
    main()
