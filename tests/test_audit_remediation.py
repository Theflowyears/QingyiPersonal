# -*- coding: utf-8 -*-
"""Regression suite verifying the 2026-12-01 audit fixes and Stage 3口径 unification."""
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
WEB = ROOT / "website"
HA = ROOT / "deploy" / "ha"
for p in (str(ROOT), str(BOT), str(HA)):
    if p not in sys.path:
        sys.path.insert(0, p)


class TestStage3UnifiedStatus(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._pdir = Path(self._tmp.name) / "persona"
        self._pdir.mkdir(parents=True, exist_ok=True)
        self._env = mock.patch.dict(
            "os.environ",
            {"DATA_DIR": self._tmp.name, "PERSONA_DATA_DIR": str(self._pdir)},
        )
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_expression_gate_and_preflight_expose_live_takeover_without_breaking_shadow_lock(self):
        import emotion_shadow
        import expression_gate
        import ops_channel
        import phase_audit
        import qingyi_preflight

        expression_gate.invalidate()
        self.addCleanup(expression_gate.invalidate)
        ops_channel.set_expression_authorization(True, "direct", by="panel-owner", note="live direct")

        with mock.patch.object(emotion_shadow, "live_state", return_value=(None, "state_missing")):
            st = expression_gate.gate_status()
        self.assertTrue(st["active"])
        self.assertTrue(st["tone_takeover_active"])
        self.assertEqual(st["stage3_scope"], "direct_live")
        self.assertFalse(st["shadow_kernel_control"])

        rep = qingyi_preflight.run_preflight(self._pdir, profile="evidence", now=1000.0)
        self.assertFalse(rep["authorization"]["expression_control"])
        self.assertTrue(rep["live_expression_status"]["operator_signoff_granted"])
        self.assertEqual(rep["live_expression_status"]["mode"], "direct")
        self.assertTrue(rep["live_expression_status"]["shadow_kernel_decoupled"])

        pa = phase_audit.audit_readiness(root=self._pdir, now=1000.0, include_candidate_replay=False)
        self.assertFalse(pa["stage3"]["expression_control"])
        self.assertTrue(pa["stage3"]["operator_direct_signoff"]["granted"])
        self.assertEqual(pa["stage3"]["operator_direct_signoff"]["mode"], "direct")


class TestHaHardening(unittest.TestCase):
    def test_parse_bool_and_nonce_replay_and_sender_check(self):
        import ha_common

        self.assertFalse(ha_common.parse_bool("false", default=True))
        self.assertFalse(ha_common.parse_bool("0", default=True))
        self.assertTrue(ha_common.parse_bool("true"))
        self.assertTrue(ha_common.parse_bool(True))

        secret = "ha_test_secret_123456"
        env = ha_common.sign_payload(secret, {"role": "hk", "qqbot_active": True}, ts=1000, sender="hk")
        cache = {}
        ok1, r1 = ha_common.verify_payload(secret, env, max_skew=90, now=1005, nonce_cache=cache, expected_sender="hk")
        self.assertTrue(ok1, r1)
        ok2, r2 = ha_common.verify_payload(secret, env, max_skew=90, now=1006, nonce_cache=cache, expected_sender="hk")
        self.assertFalse(ok2)
        self.assertEqual(r2, "replayed_nonce")
        ok3, r3 = ha_common.verify_payload(secret, env, max_skew=90, now=1006, nonce_cache={}, expected_sender="us")
        self.assertFalse(ok3)
        self.assertEqual(r3, "sender_mismatch")

    def test_probe_https_rejects_404_and_403_and_arbiter_requires_qqbot_and_us_stop(self):
        import arbiter
        import ha_common

        class _404Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(404)
                self.end_headers()
            def log_message(self, *a):
                return

        srv = http.server.HTTPServer(("127.0.0.1", 0), _404Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            res = ha_common.probe_https(f"http://127.0.0.1:{port}/admin/login", timeout=3)
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], 404)
        finally:
            srv.shutdown()
            srv.server_close()

        # web_ok=True alone must NOT make _hk_alive return True when qqbot_active=False
        st = arbiter.default_state()
        st["hk"] = {"ts": 1000.0, "qqbot_active": False, "web_ok": True}
        self.assertFalse(arbiter._hk_alive(st, 1005.0, 90.0))

        # Failback endpoint refuses switching owner to HK when US qqbot_active=True without us_stopped=True
        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "state.json"
            us_active = arbiter.default_state()
            us_active["owner"] = "us"
            us_active["state"] = "ACTIVE_US"
            us_active["us"]["qqbot_active"] = True
            ha_common.write_json_atomic(str(sf), us_active)
            sec = "arbiter_secret_123"
            with mock.patch.dict("os.environ", {"HA_STATE_FILE": str(sf), "HA_SHARED_SECRET": sec}):
                hsrv = http.server.HTTPServer(("127.0.0.1", 0), arbiter.ArbiterHandler)
                hport = hsrv.server_address[1]
                ht = threading.Thread(target=hsrv.serve_forever, daemon=True)
                ht.start()
                try:
                    import urllib.request, urllib.error
                    env_bad = ha_common.sign_payload(sec, {"operator": "ops"})
                    req_bad = urllib.request.Request(
                        f"http://127.0.0.1:{hport}/v1/failback",
                        data=json.dumps(env_bad).encode(),
                        method="POST",
                        headers={"Content-Type": "application/json"},
                    )
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        opener.open(req_bad, timeout=5)
                    self.assertEqual(ctx.exception.code, 409)
                    ctx.exception.close()

                    env_ok = ha_common.sign_payload(sec, {"operator": "ops", "us_stopped": True})
                    req_ok = urllib.request.Request(
                        f"http://127.0.0.1:{hport}/v1/failback",
                        data=json.dumps(env_ok).encode(),
                        method="POST",
                        headers={"Content-Type": "application/json"},
                    )
                    with opener.open(req_ok, timeout=5) as resp:
                        got = json.loads(resp.read().decode())
                    self.assertTrue(got["ok"])
                    self.assertEqual(got["state"]["owner"], "hk")
                finally:
                    hsrv.shutdown()
                    hsrv.server_close()

    def test_fencing_epoch_is_monotonic(self):
        import node_agent

        with tempfile.TemporaryDirectory() as td:
            ep_file = str(Path(td) / "epoch.json")
            with mock.patch.dict("os.environ", {"HA_EPOCH_FILE": ep_file}):
                self.assertEqual(node_agent.load_fencing_epoch(), 0)
                self.assertEqual(node_agent.advance_fencing_epoch(3), 3)
                self.assertEqual(node_agent.load_fencing_epoch(), 3)
                # Cannot regress epoch
                self.assertEqual(node_agent.advance_fencing_epoch(1), 3)
                self.assertEqual(node_agent.load_fencing_epoch(), 3)


class TestDirectChatCrashRecovery(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._env = mock.patch.dict("os.environ", {"DATA_DIR": self._tmp.name})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_stale_inflight_requeues_and_respects_retry_cap(self):
        import direct_chat

        enq = direct_chat.enqueue_user_message("重启恢复测试")
        msg_id = enq["message"]["id"]
        req_id = enq["request_id"]
        claimed = direct_chat.take_pending(limit=1)
        self.assertEqual(len(claimed), 1)
        self.assertEqual(direct_chat.snapshot()["in_flight"], 1)

        # Simulate worker crash past timeout -> first take_pending requeues & reclaims (retries=1)
        with mock.patch.dict("os.environ", {"DIRECT_CHAT_INFLIGHT_TIMEOUT": "0.1"}):
            time.sleep(0.15)
            reclaimed = direct_chat.take_pending(limit=1)
            self.assertEqual(len(reclaimed), 1)
            self.assertEqual(reclaimed[0]["id"], req_id)
            self.assertEqual(reclaimed[0]["retries"], 1)

            # Second crash -> retries=2 still reclaims
            time.sleep(0.15)
            reclaimed2 = direct_chat.take_pending(limit=1)
            self.assertEqual(len(reclaimed2), 1)
            self.assertEqual(reclaimed2[0]["retries"], 2)

            # Third crash -> exceeded MAX_CRASH_RETRIES -> marked error, no infinite loop
            time.sleep(0.15)
            reclaimed3 = direct_chat.take_pending(limit=1)
            self.assertEqual(reclaimed3, [])

        snap = direct_chat.snapshot()
        self.assertEqual(snap["in_flight"], 0)
        user_msg = next(m for m in snap["messages"] if m["id"] == msg_id)
        self.assertEqual(user_msg["status"], "error")


class TestWebSecurityAndConfigSafety(unittest.TestCase):
    def test_real_ip_and_visitor_location_ownership_and_atomic_saves(self):
        tmp = tempfile.mkdtemp(prefix="sec_remed_")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        script = """
import json, os, sys
from pathlib import Path
from flask import session
from werkzeug.security import generate_password_hash
sys.path.insert(0, os.environ["WEB_DIR"])
if os.environ["BOT_DIR"] not in sys.path:
    sys.path.append(os.environ["BOT_DIR"])
import app

out = {}
# 1. Spoofed X-Forwarded-For from untrusted remote IP is ignored
with app.app.test_request_context("/", environ_base={"REMOTE_ADDR": "198.51.100.77"}, headers={"X-Forwarded-For": "1.2.3.4"}):
    out["untrusted_ip"] = app.real_ip()
# 2. Local trusted reverse proxy honors X-Forwarded-For
with app.app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}, headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"}):
    out["trusted_ip"] = app.real_ip()

anon = app.app.test_client()
r_visit = anon.post("/api/visit", json={"visit_id": "v_own_1", "path": "/"})
vdata = r_visit.get_json()
out["has_token"] = bool(vdata.get("visit_token"))

# Updating someone else's visit_id without session/token -> 403
r_forbid = anon.post("/api/visitor-location", json={"visit_id": "v_other_999", "lat": 10.0, "lon": 20.0})
out["forbid_code"] = r_forbid.status_code

# Updating own visit_id with token -> 200
r_ok = anon.post("/api/visitor-location", json={"visit_id": "v_own_1", "visit_token": vdata["visit_token"], "lat": 22.3, "lon": 114.2})
out["ok_code"] = r_ok.status_code

# Admin concurrent atomic config saves for models-config & custom-memory
admin = app.app.test_client()
with admin.session_transaction() as s:
    s["ceylan_admin"] = True
    s["ceylan_role"] = "admin"
    s["bot_control_csrf"] = "test-ctrl-csrf"
rm = admin.post("/admin/api/bot/models-config", json={"role": "text", "name": "m1", "model": "qwen3.8-flash", "api_key": "k-secret"})
rc = admin.post("/admin/api/bot/custom-memory", json={"action": "add", "text": "记住一条新笔记"})
import ceylan_dashboard_models
with app.app.test_request_context("/admin/api/bot/models-config", method="POST", json={"role": "text", "name": "m2", "model": "qwen3.8-flash", "api_key": "k-dm"}):
    session["ceylan_admin"] = True
    r_dm = ceylan_dashboard_models.api_models_config()
out["models_ok"] = (rm.status_code == 200) and (r_dm.status_code == 200) and (Path(os.environ["DATA_DIR"]) / "models_config.json").is_file()
out["cmem_ok"] = rc.status_code == 200 and rc.get_json().get("count") == 1
print("RESULT" + json.dumps(out))
"""
        env = dict(os.environ)
        from werkzeug.security import generate_password_hash
        env.update({
            "WEB_DIR": str(WEB),
            "BOT_DIR": str(BOT),
            "DATA_DIR": str(Path(tmp) / "data"),
            "CEYLAN_SECRET_KEY": "audit-test-secret",
            "CEYLAN_ADMIN_USER": "boss",
            "CEYLAN_ADMIN_HASH": generate_password_hash("test-pw"),
            "CEYLAN_DB_PATH": str(Path(tmp) / "visitors.db"),
            "CEYLAN_TELEMETRY_DB": str(Path(tmp) / "tel.db"),
            "CEYLAN_CONTROL_DB": str(Path(tmp) / "ctrl.db"),
            "CEYLAN_KEYS_DB": str(Path(tmp) / "keys.db"),
            "CEYLAN_CLIPBOARD_DB": str(Path(tmp) / "clip.db"),
            "CEYLAN_CONTROL_DIR": str(Path(tmp) / "ctrl-v4"),
            "FORCE_SECURE_COOKIES": "0",
        })
        proc = subprocess.run([sys.executable, "-c", script], env=env, cwd=str(WEB),
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        line = next(l for l in proc.stdout.splitlines() if l.startswith("RESULT"))
        res = json.loads(line[len("RESULT"):])
        self.assertEqual(res["untrusted_ip"], "198.51.100.77")
        self.assertEqual(res["trusted_ip"], "203.0.113.9")
        self.assertTrue(res["has_token"])
        self.assertEqual(res["forbid_code"], 403)
        self.assertEqual(res["ok_code"], 200)
        self.assertTrue(res["models_ok"])
        self.assertTrue(res["cmem_ok"])


class TestLockAndGroupBudget(unittest.TestCase):
    def test_round_lock_denies_other_holder_within_grace_and_zero_budget(self):
        import group_memory_store
        import ops_autopilot

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict("os.environ", {"DATA_DIR": td, "OPS_ROUND_HOLDER": "runner-a"}):
                ok1, _ = ops_autopilot.acquire_round_lock()
                self.assertTrue(ok1)
                with mock.patch.dict("os.environ", {"OPS_ROUND_HOLDER": "runner-b"}):
                    ok2, info = ops_autopilot.acquire_round_lock()
                    self.assertFalse(ok2)
                    self.assertEqual(info.get("holder"), "runner-a")
                    self.assertFalse(ops_autopilot.release_round_lock())
                self.assertTrue(ops_autopilot.release_round_lock())

            with mock.patch.dict("os.environ", {"DATA_DIR": td}):
                group_memory_store.add_entry("999001", "测试", "测试群记忆")
                self.assertEqual(group_memory_store.build_context("999001", "测试", budget=0), "")


if __name__ == "__main__":
    unittest.main()
