"""Unit & integration tests for 3-node HA failover, HMAC relay, SQLite sync, and QR email alerts."""
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HA_DIR = ROOT / "deploy" / "ha"
if str(HA_DIR) not in sys.path:
    sys.path.insert(0, str(HA_DIR))

import arbiter     # noqa: E402
import ha_common   # noqa: E402
import sync_backup # noqa: E402


class HmacSecurityTests(unittest.TestCase):
    def test_sign_verify_tamper_and_stale_rejected(self):
        secret = "test_secret_hex_123456"
        env = ha_common.sign_payload(secret, {"role": "hk", "qqbot_active": True}, ts=1000)
        ok, reason = ha_common.verify_payload(secret, env, max_skew=90, now=1020)
        self.assertTrue(ok, reason)

        # Tampered payload must fail
        tampered = dict(env, payload={"role": "hk", "qqbot_active": False})
        ok2, reason2 = ha_common.verify_payload(secret, tampered, max_skew=90, now=1020)
        self.assertFalse(ok2)
        self.assertEqual(reason2, "bad_sig")

        # Replay outside max_skew must fail
        ok3, reason3 = ha_common.verify_payload(secret, env, max_skew=90, now=1200)
        self.assertFalse(ok3)
        self.assertEqual(reason3, "stale_ts")


class QuorumStateMachineTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "HEARTBEAT_STALE_SEC": 90.0,
            "FAILOVER_GRACE_SEC": 180.0,
            "PROBE_FAIL_THRESHOLD": 3,
            "AUTO_FAILOVER": True,
        }

    def test_brief_hk_jitter_never_triggers_failover(self):
        st = arbiter.default_state()
        t0 = 10000.0
        st["hk"] = {"ts": t0 - 120.0, "qqbot_active": True, "web_ok": True}
        st["us"] = {"ts": t0, "standby_ready": True, "hk_probe_ok": False, "qqbot_active": False}
        st["au"] = {"last_probe_ts": t0, "hk_probe_ok": False, "au_probe_fails": 2}
        _, ev1 = arbiter.evaluate_state(st, now=t0, cfg=self.cfg)
        self.assertEqual(st["state"], "SUSPECT_HK")
        self.assertEqual(st["owner"], "hk")
        self.assertEqual(ev1, [])
        self.assertEqual(arbiter.directive_for("us", st)["action"], "standby")

        # HK probe recovers before grace expires -> immediate back to ACTIVE_HK
        t1 = t0 + 40.0
        st["au"].update({"hk_probe_ok": True, "au_probe_fails": 0})
        arbiter.evaluate_state(st, now=t1, cfg=self.cfg)
        self.assertEqual(st["state"], "ACTIVE_HK")
        self.assertEqual(st["owner"], "hk")

    def test_three_node_quorum_promotes_us_and_fences_recovering_hk(self):
        st = arbiter.default_state()
        t0 = 20000.0
        st["hk"] = {"ts": t0 - 150.0, "qqbot_active": False, "web_ok": False}
        st["us"] = {"ts": t0, "standby_ready": True, "hk_probe_ok": False, "qqbot_active": False}
        st["au"] = {"last_probe_ts": t0, "hk_probe_ok": False, "au_probe_fails": 1}
        arbiter.evaluate_state(st, now=t0, cfg=self.cfg)
        self.assertEqual(st["state"], "SUSPECT_HK")

        # After grace >= 180s and au_probe_fails >= 3 and US agrees HK unreachable -> ACTIVE_US
        t1 = t0 + 190.0
        st["us"]["ts"] = t1
        st["au"].update({"last_probe_ts": t1, "hk_probe_ok": False, "au_probe_fails": 3})
        _, ev = arbiter.evaluate_state(st, now=t1, cfg=self.cfg)
        self.assertEqual(st["owner"], "us")
        self.assertEqual(st["state"], "ACTIVE_US")
        self.assertEqual(ev[0]["type"], "failover_to_us")
        self.assertEqual(arbiter.directive_for("us", st)["action"], "promote")

        # HK later recovers while US owns primary -> HK gets fenced!
        t2 = t1 + 60.0
        st["hk"] = {"ts": t2, "qqbot_active": True, "web_ok": True}
        st["us"]["qqbot_active"] = True
        _, ev_rec = arbiter.evaluate_state(st, now=t2, cfg=self.cfg)
        self.assertEqual(arbiter.directive_for("hk", st)["action"], "fence_hk")
        self.assertEqual(ev_rec[0]["type"], "hk_recovered_fenced")

    def test_non_mutating_simulation_preserves_live_state(self):
        live = arbiter.default_state()
        live["hk"]["ts"] = time.time()
        live["hk"]["qqbot_active"] = True
        before = dict(live)
        sim = arbiter.simulate_failover_cycle(live, cfg=self.cfg)
        self.assertTrue(sim["ok"])
        self.assertEqual(live["owner"], before["owner"])
        self.assertEqual(live["state"], "ACTIVE_HK")
        self.assertEqual(live["epoch"], before["epoch"])

    def test_maintenance_mode_blocks_failover(self):
        st = arbiter.default_state()
        st["maintenance"] = True
        st["au"] = {"hk_probe_ok": False, "au_probe_fails": 5}
        st["us"] = {"ts": 5000.0, "standby_ready": True, "hk_probe_ok": False}
        _, ev = arbiter.evaluate_state(st, now=5000.0, cfg=self.cfg)
        self.assertEqual(st["owner"], "hk")
        self.assertEqual(st["state"], "ACTIVE_HK")
        self.assertEqual(ev, [])


class EmailAndBackupSnapshotTests(unittest.TestCase):
    def test_qr_email_builds_inline_and_attachment_png_dry_run(self):
        png = ha_common.sample_qr_png()
        self.assertTrue(png.startswith(b"\x89PNG"))
        res = ha_common.send_ha_email(
            {"to": "owner@example.com", "host": "smtp.example.com", "user": "bot@example.com", "port": "465"},
            "[测试] 请扫码",
            "请扫描附件二维码。",
            html_body="<p>扫码：<img src='cid:qr_png'></p>",
            attachments=[{"filename": "napcat_qr.png", "data": png, "subtype": "png", "cid": "qr_png"}],
            dry_run=True,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["dry_run"])
        self.assertGreater(res["message_bytes"], len(png))

    def test_stage_snapshot_uses_sqlite_backup_and_excludes_qq_session(self):
        tmp = tempfile.mkdtemp(prefix="ha_snap_")
        try:
            src = os.path.join(tmp, "src")
            nap = os.path.join(tmp, "napcat")
            stage = os.path.join(tmp, "stage")
            os.makedirs(os.path.join(src, "bot"))
            os.makedirs(os.path.join(src, "desktop", "qq_native"))
            os.makedirs(os.path.join(src, "data", "persona"))
            os.makedirs(os.path.join(nap, "qq"))
            os.makedirs(os.path.join(nap, "config"))
            os.makedirs(os.path.join(nap, "plugins"))

            with open(os.path.join(src, "launcher.py"), "w", encoding="utf-8") as f:
                f.write("# launcher\n")
            with open(os.path.join(src, "desktop", "qq_native", "transport.py"), "w", encoding="utf-8") as f:
                f.write("# native transport\n")
            with open(os.path.join(src, "config.env"), "w", encoding="utf-8") as f:
                f.write("WATCHDOG_PUBLIC_URL=https://primary.invalid\n")
            with open(os.path.join(nap, "qq", "session.token"), "w", encoding="utf-8") as f:
                f.write("SECRET_SESSION")
            with open(os.path.join(nap, "config", "onebot11.json"), "w", encoding="utf-8") as f:
                f.write("{}")

            db_path = os.path.join(src, "data", "persona", "persona.db")
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE t (x TEXT)")
            conn.execute("INSERT INTO t VALUES ('ok')")
            conn.commit()

            manifest = sync_backup.stage_snapshot(src, stage, napcat_root=nap)
            conn.close()

            self.assertEqual(manifest["db_count"], 1)
            backed_db = os.path.join(stage, "data", "persona", "persona.db")
            ok, detail = ha_common.check_sqlite_db(backed_db)
            self.assertTrue(ok, detail)
            self.assertFalse(os.path.exists(backed_db + "-wal"))
            self.assertFalse(os.path.exists(os.path.join(stage, "napcat", "qq")))
            self.assertTrue(os.path.isfile(os.path.join(stage, "napcat", "config", "onebot11.json")))
            self.assertTrue(os.path.isfile(os.path.join(stage, "desktop", "qq_native", "transport.py")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
