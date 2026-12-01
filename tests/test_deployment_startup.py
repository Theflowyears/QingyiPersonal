"""Scoped acceptance of the cold-start handshake and deployment guide."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from flask import Flask

import setup
from deploy import topology, visual_installer
from deploy.startup import local_ready, put_stop_request, startup_proof, stop_requested, write_state
from website import deployment


class DeploymentTests(unittest.TestCase):
    def test_archive_has_distinct_modes_and_never_enables_backup_at_boot(self):
        for mode in topology.MODES:
            plan = {"mode": mode, "role": "standby" if mode in {"pair", "quorum"} else "primary"}
            with self.subTest(mode=mode), ZipFile(BytesIO(topology.archive(plan))) as archive:
                names = archive.namelist()
                self.assertIn("README.md", names)
                if mode == "local":
                    self.assertNotIn("qqbot.service", names)
                else:
                    unit = archive.read("qqbot.service")
                    self.assertIn(b"/opt/qqbot/venv/bin/python", unit)
                    self.assertEqual(b"WantedBy=multi-user.target" in unit, mode == "single")
                self.assertEqual("qqbot-arbiter.service" in names, mode == "quorum")
                if mode == "quorum":
                    env = archive.read("ha.env.example")
                    self.assertIn(b"HA_PREVIEW_ONLY=1", env)
                    self.assertIn(b"HA_SSH_STRICT=1", env)
                    self.assertIn(b"AUTO_FAILOVER=0", env)
                    self.assertIn(b"HA_SHARED_SECRET=\n", env)
                    self.assertIn(b"--role us", archive.read("qingyi-ha-heartbeat.service"))

    def test_plan_rejects_incompatible_roles_and_unit_injection(self):
        for raw in ({"mode": "single", "role": "standby"}, {"mode": "pair", "service_user": "root"},
                    {"mode": "pair", "app_dir": "/opt/../etc"}, {"mode": "pair", "app_dir": "/tmp/a b"},
                    {"mode": "quorum", "primary_probe": "https://x.example/api?token=test"},
                    {"mode": "quorum", "arbiter_host": "example.com -x"}, {"extra_secret": "fixture"}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                topology.validate(raw)

    def test_admin_page_and_export_require_admin_and_do_not_change_a_plan(self):
        app = Flask(__name__)
        app.secret_key = "test"
        deployment.install(app)
        client = app.test_client()
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"DATA_DIR": directory}):
            self.assertEqual(client.get("/admin/api/deployment/state").status_code, 401)
            with client.session_transaction() as session:
                session.update(ceylan_admin=True, ceylan_role="observer")
            self.assertEqual(client.post("/admin/api/deployment/export", json={"mode": "single"}).status_code, 403)
            with client.session_transaction() as session:
                session["ceylan_role"] = "admin"
            self.assertIn(b"qingyi", client.get("/admin/deployment").data.lower())
            self.assertFalse(client.get("/admin/api/deployment/state").json["recorded"])
            exported = client.post("/admin/api/deployment/export", json={"mode": "single"})
            self.assertEqual(exported.status_code, 200)
            self.assertFalse((Path(directory) / "deployment.json").exists())

    def test_first_install_prepares_standby_without_starting_it(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env.example").write_text("WEB_PORT=5000\n", encoding="utf-8")
            args, overrides = visual_installer.validate({
                "password": "fixture-password-00", "deployment": {"mode": "pair", "role": "standby"}
            })
            with patch.object(setup, "ROOT", root), patch.object(setup, "portable_runtime", return_value=True), \
                    patch.object(setup, "start_stack") as start:
                installation = visual_installer.Installation(setup)
                installation.install(args, overrides, args.port)
                start.assert_not_called()
            self.assertEqual(installation.status()["phase"], "prepared")
            self.assertEqual(topology.load(root / "data")[0]["role"], "standby")
            self.assertTrue((root / "config.env").is_file())


class StartupReceiptTests(unittest.TestCase):
    def test_foreign_listener_does_not_pass_the_boot_handshake(self):
        boot_id = "a" * 32

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                challenge = self.headers.get("X-Qingyi-Challenge")
                self.send_response(204)
                self.send_header("X-Qingyi-Proof", startup_proof(boot_id, challenge))
                self.end_headers()

            def log_message(self, *_):
                pass

        with TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as web:
            Thread(target=web.serve_forever, daemon=True).start()
            try:
                folder = Path(directory)
                port = web.server_port
                self.assertFalse(local_ready(folder, port))
                write_state(folder, {"boot_id": "b" * 32, "phase": "running"})
                self.assertFalse(local_ready(folder, port))
                write_state(folder, {"boot_id": boot_id, "phase": "starting"})
                self.assertTrue(local_ready(folder, port))
                put_stop_request(folder, "b" * 32)
                self.assertFalse(stop_requested(folder, boot_id))
                put_stop_request(folder, boot_id)
                self.assertTrue(stop_requested(folder, boot_id))
            finally:
                web.shutdown()
