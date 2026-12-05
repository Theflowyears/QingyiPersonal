# -*- coding: utf-8 -*-
"""Regression tests for web asset caching, ETag 304, and gzip response compression."""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "website")

SCRIPT = textwrap.dedent('''
    import gzip, json, os, sys
    sys.path.insert(0, os.environ["WEB_DIR"])
    import app

    client = app.app.test_client()
    assert client.post(
        "/admin/login",
        data={"username": os.environ["CEYLAN_ADMIN_USER"], "password": "admin-pass"},
    ).status_code in (200, 302)

    # 1. Static text asset without gzip
    r_plain = client.get("/admin/assets/console.js", headers={"Accept-Encoding": "identity"})
    assert r_plain.status_code == 200
    assert "Content-Encoding" not in r_plain.headers
    etag = r_plain.headers.get("ETag")
    assert etag
    assert "Accept-Encoding" in r_plain.headers.get("Vary", "")

    # 2. Static text asset with gzip
    r_gz = client.get("/admin/assets/console.js", headers={"Accept-Encoding": "gzip, deflate"})
    assert r_gz.status_code == 200
    assert r_gz.headers.get("Content-Encoding") == "gzip"
    assert gzip.decompress(r_gz.data) == r_plain.data
    assert len(r_gz.data) < len(r_plain.data)

    # 3. Conditional ETag -> 304
    r_304 = client.get("/admin/assets/console.js", headers={"If-None-Match": etag, "Accept-Encoding": "gzip"})
    assert r_304.status_code == 304

    # 4. Dynamic large HTML page (/admin/dashboard) gzip + passthrough
    d_plain = client.get("/admin/dashboard", headers={"Accept-Encoding": "identity"})
    assert d_plain.status_code == 200
    assert "Content-Encoding" not in d_plain.headers
    d_gz = client.get("/admin/dashboard", headers={"Accept-Encoding": "gzip"})
    assert d_gz.status_code == 200
    assert d_gz.headers.get("Content-Encoding") == "gzip"
    assert gzip.decompress(d_gz.data) == d_plain.data
    assert len(d_gz.data) < len(d_plain.data)

    # 5. Dynamic JSON endpoint (/admin/api/bot/effective-config) gzip
    j_plain = client.get("/admin/api/bot/effective-config", headers={"Accept-Encoding": "identity"})
    assert j_plain.status_code == 200
    j_gz = client.get("/admin/api/bot/effective-config", headers={"Accept-Encoding": "gzip"})
    assert j_gz.status_code == 200
    if len(j_plain.data) >= 1024:
        assert j_gz.headers.get("Content-Encoding") == "gzip"
        assert gzip.decompress(j_gz.data) == j_plain.data

    print(json.dumps({
        "ok": True,
        "js_plain": len(r_plain.data),
        "js_gz": len(r_gz.data),
        "dash_plain": len(d_plain.data),
        "dash_gz": len(d_gz.data),
    }))
''')


class WebPerformanceTests(unittest.TestCase):
    def test_asset_etag_and_gzip_compression(self):
        from werkzeug.security import generate_password_hash
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            env = dict(
                os.environ,
                WEB_DIR=WEB,
                PYTHONPATH=WEB,
                WEB_HOST="127.0.0.1",
                DATA_DIR=os.path.join(tmp, "data"),
                QQ_DRY_RUN="1",
                PYTHONUTF8="1",
                PYTHONIOENCODING="utf-8",
                CEYLAN_SECRET_KEY="test-only",
                CEYLAN_ADMIN_USER="boss",
                CEYLAN_ADMIN_HASH=generate_password_hash("admin-pass"),
                CEYLAN_DB_PATH=os.path.join(tmp, "visitors.db"),
                CEYLAN_TELEMETRY_DB=os.path.join(tmp, "telemetry.db"),
                CEYLAN_CONTROL_DB=os.path.join(tmp, "control.db"),
                CEYLAN_KEYS_DB=os.path.join(tmp, "keys.db"),
                CEYLAN_CLIPBOARD_DB=os.path.join(tmp, "clipboard.db"),
                CEYLAN_CONTROL_DIR=os.path.join(tmp, "control-v4"),
            )
            proc = subprocess.run(
                [sys.executable, "-c", SCRIPT],
                env=env,
                cwd=WEB,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(0, proc.returncode, proc.stderr or proc.stdout)
            res = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(res["ok"])
            self.assertLess(res["js_gz"], res["js_plain"])
            self.assertLess(res["dash_gz"], res["dash_plain"])


if __name__ == "__main__":
    unittest.main()
