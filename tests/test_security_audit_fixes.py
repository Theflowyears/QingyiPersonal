"""Regression tests for full-stack P0/P1/P2 security & robustness audit fixes."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
WEB = ROOT / "website"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import custom_memory       # noqa: E402
import local_attachments   # noqa: E402
import safe_store          # noqa: E402


class BackendHardeningTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sec_bot_")
        self._old = os.environ.get("DATA_DIR")
        os.environ["DATA_DIR"] = self.dir

    def tearDown(self):
        if self._old is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_xlsx_rejects_doctype_and_spoofed_zip_bomb(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "xl/worksheets/sheet1.xml",
                '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><worksheet/>',
            )
        with self.assertRaises(ValueError):
            local_attachments._xlsx_rows(buf.getvalue())

        # Large highly compressible payload exceeding MAX_FILE (2,097,152 bytes) when read incrementally
        big = io.BytesIO()
        with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "xl/sharedStrings.xml",
                "<sst>" + ("<si><t>A</t></si>" * 140000) + "</sst>",
            )
            zf.writestr("xl/worksheets/sheet1.xml", "<worksheet><sheetData/></worksheet>")
        with self.assertRaises(ValueError):
            local_attachments._xlsx_rows(big.getvalue())

    def test_file_transaction_serializes_threads_cleanly(self):
        target = os.path.join(self.dir, "tx.json")
        errors = []
        counter = {"val": 0}

        def worker():
            try:
                for _ in range(25):
                    with safe_store.file_transaction(target):
                        v = counter["val"]
                        counter["val"] = v + 1
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(counter["val"], 100)

    def test_custom_memory_resolves_data_dir_at_call_time(self):
        d1 = tempfile.mkdtemp(prefix="cm1_")
        d2 = tempfile.mkdtemp(prefix="cm2_")
        self.addCleanup(shutil.rmtree, d1, True)
        self.addCleanup(shutil.rmtree, d2, True)
        with patch.dict(os.environ, {"DATA_DIR": d1}):
            custom_memory.add("只留在目录一")
            self.assertEqual(len(custom_memory.load()), 1)
        with patch.dict(os.environ, {"DATA_DIR": d2}):
            self.assertEqual(custom_memory.load(), [])


class WebSecurityAuditTests(unittest.TestCase):
    def test_p0_p1_web_guards_in_subprocess(self):
        from werkzeug.security import generate_password_hash
        tmp = tempfile.mkdtemp(prefix="sec_web_")
        self.addCleanup(shutil.rmtree, tmp, True)
        script = textwrap.dedent("""
            import json, os, sys
            sys.path.insert(0, os.environ["WEB_DIR"])
            import app

            out = {}
            out["cookie_secure"] = bool(app.app.config.get("SESSION_COOKIE_SECURE"))
            out["max_content_length"] = int(app.app.config.get("MAX_CONTENT_LENGTH") or 0)

            anon = app.app.test_client()
            out["anon_status"] = anon.get("/api/status").status_code
            out["anon_emojis"] = anon.get("/admin/api/bot/emojis").status_code

            admin = app.app.test_client()
            with admin.session_transaction() as s:
                s["ceylan_admin"] = True
                s["ceylan_role"] = "admin"
            out["admin_status"] = admin.get("/api/status").status_code
            out["admin_emojis"] = admin.get("/admin/api/bot/emojis").status_code

            # Cross-site Origin / Sec-Fetch-Site rejection across mutating routes
            out["csrf_origin_send"] = admin.post(
                "/admin/api/direct-chat/send",
                json={"text": "x"},
                headers={"Origin": "https://evil.example"},
            ).status_code
            out["csrf_fetch_site"] = admin.post(
                "/admin/api/bot/custom-memory",
                json={"action": "add", "text": "x"},
                headers={"Sec-Fetch-Site": "cross-site"},
            ).status_code
            out["csrf_proxy_port_allow"] = admin.post(
                "/admin/api/direct-chat/clear",
                json={},
                headers={"Host": "localhost", "Origin": "https://localhost:9443"},
            ).status_code
            out["csrf_proxy_bad_host"] = admin.post(
                "/admin/api/direct-chat/clear",
                json={},
                headers={"Host": "localhost", "Origin": "https://evil.example:9443"},
            ).status_code
            out["csrf_port_mismatch_block"] = admin.post(
                "/admin/api/direct-chat/clear",
                json={},
                headers={"Host": "localhost:5000", "Origin": "http://localhost:9999"},
            ).status_code

            # Observer blocked from private personal read endpoints
            obs = app.app.test_client()
            with obs.session_transaction() as s:
                s["ceylan_admin"] = True
                s["ceylan_role"] = "observer"
            out["obs_photo"] = obs.get("/admin/api/bot/photo").status_code
            out["obs_wishes"] = obs.get("/admin/api/bot/wishes").status_code
            out["obs_custom_mem"] = obs.get("/admin/api/bot/custom-memory").status_code
            out["obs_clipboard"] = obs.get("/admin/api/clipboard").status_code

            # CSV formula injection neutralization
            anon.post("/api/visit", json={
                "visit_id": "v_csv_1",
                "path": "=CMD|' /C calc'!A0",
                "referrer": "+SUM(1,2)",
            })
            csv_body = admin.get("/admin/export.csv").get_data(as_text=True)
            out["csv_safe_eq"] = ("'=CMD|" in csv_body) and ("\\n=CMD|" not in csv_body)
            out["csv_safe_plus"] = ("'+SUM(1,2)" in csv_body)

            # Public rate limiting
            codes = [anon.post("/api/visit", json={"visit_id": "rl_" + str(i), "path": "/"}).status_code
                     for i in range(65)]
            out["rate_limit_429"] = (429 in codes)

            print("RESULT" + json.dumps(out, ensure_ascii=True))
        """)
        env = dict(os.environ)
        env.update({
            "WEB_DIR": str(WEB),
            "PYTHONPATH": str(WEB),
            "PYTHONIOENCODING": "utf-8",
            "WEB_HOST": "127.0.0.1",
            "FORCE_SECURE_COOKIES": "1",
            "CEYLAN_SECRET_KEY": "test-only",
            "CEYLAN_ADMIN_USER": "boss",
            "CEYLAN_ADMIN_HASH": generate_password_hash("admin-pass"),
            "CEYLAN_DB_PATH": os.path.join(tmp, "visitors.db"),
            "CEYLAN_TELEMETRY_DB": os.path.join(tmp, "telemetry.db"),
            "CEYLAN_CONTROL_DB": os.path.join(tmp, "control.db"),
            "CEYLAN_KEYS_DB": os.path.join(tmp, "keys.db"),
            "CEYLAN_CLIPBOARD_DB": os.path.join(tmp, "clipboard.db"),
            "CEYLAN_CONTROL_DIR": os.path.join(tmp, "control-v4"),
            "DATA_DIR": os.path.join(tmp, "data"),
        })
        proc = subprocess.run([sys.executable, "-c", script], env=env, cwd=str(WEB),
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + "\n" + proc.stderr[-1500:])
        line = next((l for l in proc.stdout.splitlines() if l.startswith("RESULT")), "")
        self.assertTrue(line, proc.stdout[-1000:])
        res = json.loads(line[len("RESULT"):])
        self.assertTrue(res["cookie_secure"])
        self.assertGreaterEqual(res["max_content_length"], 1024 * 1024)
        self.assertEqual(res["anon_status"], 401)
        self.assertEqual(res["anon_emojis"], 401)
        self.assertEqual(res["admin_status"], 200)
        self.assertEqual(res["admin_emojis"], 200)
        self.assertEqual(res["csrf_origin_send"], 403)
        self.assertEqual(res["csrf_fetch_site"], 403)
        self.assertEqual(res["csrf_proxy_port_allow"], 200)
        self.assertEqual(res["csrf_proxy_bad_host"], 403)
        self.assertEqual(res["csrf_port_mismatch_block"], 403)
        self.assertEqual(res["obs_photo"], 403)
        self.assertEqual(res["obs_wishes"], 403)
        self.assertEqual(res["obs_custom_mem"], 403)
        self.assertEqual(res["obs_clipboard"], 403)
        self.assertTrue(res["csv_safe_eq"])
        self.assertTrue(res["csv_safe_plus"])
        self.assertTrue(res["rate_limit_429"])


if __name__ == "__main__":
    unittest.main()
