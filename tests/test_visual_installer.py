import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import setup
from deploy.visual_installer import test_connection as probe_connection, validate
from deploy import setup_connections as connections


class VisualInstallationTests(unittest.TestCase):
    def test_empty_qq_starts_direct_only_and_model_can_be_deferred(self):
        args, env = validate({"password": "test-password-1234", "port": "5001"})
        self.assertEqual(args.port, 5001)
        self.assertEqual(env["ONEBOT_ENABLED"], "0")
        self.assertEqual(env["QQ_DRY_RUN"], "1")
        self.assertEqual(env["WEB_HOST"], "127.0.0.1")
        self.assertEqual(env["LLM_TEXT_API_KEY"], "")

    def test_credentials_in_endpoint_or_control_characters_are_rejected(self):
        for fields in (
            {"model_url": "https://u:p@example.com/v1", "model_key": "api-key", "model_name": "text"},
            {"model_url": "http://example.com/v1", "model_key": "api-key", "model_name": "text"},
            {"onebot_url": "ws://example.com:3001"},
            {"name": "example\nWEB_HOST=0.0.0.0"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate({"password": "test-password-1234", **fields})

    def test_selected_local_onebot_is_configured(self):
        _, env = validate({"password": "test-password-1234", "onebot_url": "ws://127.0.0.1:3001",
                           "onebot_token": "test-local-access"})
        self.assertEqual(env["ONEBOT_ENABLED"], "1")
        self.assertEqual(env["QQ_DRY_RUN"], "0")
        self.assertEqual(env["ONEBOT_ACCESS_TOKEN"], "test-local-access")

    def test_setup_does_not_replace_existing_config(self):
        with tempfile.TemporaryDirectory() as sandbox:
            root = Path(sandbox)
            (root / ".env.example").write_text("WEB_PORT=5000\n", encoding="utf-8")
            args, env = validate({"password": "test-password-1234", "port": "5001"})
            with patch.object(setup, "ROOT", root):
                cfg, created, _ = setup.gen_config(args, overrides=env)
                self.assertTrue(created)
                original = cfg.read_bytes()
                self.assertIn(b"WEB_PORT=5001", original)
                self.assertIn(b"ONEBOT_ENABLED=0", original)
                _, created, _ = setup.gen_config(args, overrides={"WEB_PORT": "5002"})
                self.assertFalse(created)
                self.assertEqual(cfg.read_bytes(), original)
                with self.assertRaises(FileExistsError):
                    setup.write_config(cfg, "WEB_PORT=5003\n")
                self.assertEqual(cfg.read_bytes(), original)

    def test_probe_only_sends_sample_to_the_chosen_model(self):
        with patch("deploy.visual_installer.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b'{"choices":[{"message":{"content":"ok"}}]}'
            model = {"model_url": "http://127.0.0.1:7777/v1", "model_key": "fixture-key", "model_name": "fixture"}
            self.assertEqual(probe_connection(model), {"message": "模型连接成功"})
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "http://127.0.0.1:7777/v1/chat/completions")
            self.assertEqual(request.get_header("Authorization"), "Bearer fixture-key")
            self.assertNotIn(b"fixture-key", request.data)

    def test_provider_urls_match_the_normal_runtime_path(self):
        from bot.llm_router import ModelConfig
        for base, prefix in (
            ("https://api.deepseek.com", "https://api.deepseek.com"),
            ("https://api.example.com", "https://api.example.com/v1"),
            ("https://api.example.com/v1", "https://api.example.com/v1"),
            ("https://api.example.com/compatible-mode", "https://api.example.com/compatible-mode/v1"),
            ("https://api.example.com/compatible-mode/v1", "https://api.example.com/compatible-mode/v1"),
            ("https://api.example.com/custom/chat/completions", "https://api.example.com/custom"),
        ):
            with self.subTest(base=base):
                expected = prefix + "/chat/completions"
                self.assertEqual(ModelConfig("text", base, "fake", "test").url, expected)
                self.assertEqual(connections.chat_endpoint(base), expected)

    def test_auto_discovery_and_config_import_keep_token_on_server(self):
        fixture = {"network": {"websocketServers": [
            {"enable": True, "host": "0.0.0.0", "port": 39425, "token": "synthetic-gateway-secret"},
            {"enable": True, "host": "remote.example.com", "port": 39426, "token": "ignored"},
        ]}}
        secret = b"discovery-session"
        with tempfile.TemporaryDirectory() as folder, patch.object(connections, "listening", return_value=False):
            root = Path(folder)
            encoded = json.dumps(fixture)
            (root / "onebot11.json").write_text(encoded, encoding="utf-8")
            with patch.dict(os.environ, {"NAPCAT_CONFIG_DIR": folder}):
                rows = connections.candidates(root / "config.env", secret)
                match = next(row for row in rows if row["address"] == "ws://127.0.0.1:39425")
                self.assertTrue(match["has_token"])
                self.assertNotIn("synthetic-gateway-secret", json.dumps(match))
                self.assertEqual(connections.select_connection({"candidate": match["id"]}, root / "config.env", secret),
                                 ("ws://127.0.0.1:39425", "synthetic-gateway-secret", "napcat"))
                with self.assertRaises(ValueError):
                    connections.select_connection({"candidate": match["id"]}, root / "config.env", b"different")
        self.assertEqual(len(connections.import_options({"onebot_config": fixture})["options"]), 1)

    def test_onebot_fixture_is_read_only_and_masks_the_account(self):
        from websockets.sync.server import serve

        seen = []

        def handle(ws):
            req = json.loads(ws.recv(timeout=3))
            seen.append((req["action"], ws.request.headers.get("Authorization")))
            ws.send(json.dumps({"status": "ok", "echo": req["echo"], "data": {"user_id": 12345678}}))

        with serve(handle, "127.0.0.1", 0) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                result = connections.probe_onebot(f"ws://127.0.0.1:{server.socket.getsockname()[1]}", "sample-token")
            finally:
                server.shutdown()
                worker.join(timeout=5)
        self.assertEqual(result["state"], "online")
        self.assertEqual(result["account_tail"], "5678")
        self.assertNotIn("12345678", json.dumps(result))
        self.assertEqual(seen, [("get_login_info", "Bearer sample-token")])

    def test_models_list_uses_the_same_provider_prefix(self):
        with patch.object(connections, "model_request", return_value={"data": [
            {"id": "text-fixture"}, {"id": "<invalid>"}, {"id": "text-fixture"}
        ]}) as get:
            self.assertEqual(connections.list_models("https://api.example.com/v1", "synthetic-key"), ["text-fixture"])
            get.assert_called_once_with("https://api.example.com/v1/models", "synthetic-key")

    def test_saved_text_model_is_loaded_by_the_chat_runtime(self):
        from bot import llm_router as router

        original = router.ModelConfig("env", "https://api.example.com/v1", "fixture-env", "original")
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"DATA_DIR": folder}),
            patch.object(router, "LLM_TEXT", original),
        ):
            config = Path(folder) / "models_config.json"
            config.write_text(json.dumps({"text": {"model": "same-provider"}}), encoding="utf-8")
            self.assertEqual(router.get_text_model().model, "same-provider")
            config.write_text(json.dumps({"text": {
                "base_url": "https://new-api.example.org/v1", "model": "missing-new-key"
            }}), encoding="utf-8")
            self.assertIs(router.get_text_model(), original)
            config.write_text(json.dumps({"text": {
                "base_url": "https://new-api.example.org/v1", "model": "new-model", "api_key": "fixture-new"
            }}), encoding="utf-8")
            self.assertEqual(router.get_text_model().model, "new-model")
            self.assertEqual(router.get_text_model().api_key, "fixture-new")

    def test_local_connections_discovers_data_napcat_and_probe_provides_hints(self):
        fixture = {"network": {"websocketServers": [
            {"enable": True, "host": "127.0.0.1", "port": 39431, "token": "synthetic-napcat-secret"},
        ]}}
        secret = b"discovery-session-v2"
        with tempfile.TemporaryDirectory() as folder, patch.object(connections, "listening", return_value=False):
            root = Path(folder)
            cfg_file = root / "data" / "napcat" / "config" / "onebot11.json"
            cfg_file.parent.mkdir(parents=True)
            cfg_file.write_text(json.dumps(fixture), encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NAPCAT_CONFIG_DIR", None)
                rows = connections.candidates(root / "config.env", secret)
            match = next(row for row in rows if row["address"] == "ws://127.0.0.1:39431")
            self.assertTrue(match["has_token"])
            self.assertNotIn("synthetic-napcat-secret", json.dumps(match))

        missing = connections.probe_onebot("", "")
        self.assertEqual(missing["state"], "missing")
        self.assertTrue(missing.get("hint"))
        with patch("websockets.sync.client.connect", side_effect=ConnectionRefusedError("refused")):
            refused = connections.probe_onebot("ws://127.0.0.1:39432", "")
        self.assertEqual(refused["state"], "unreachable")
        self.assertIn("WebSocket", refused["hint"])

    def test_visual_installer_status_and_docker_never_restarts_existing_container(self):
        from deploy import visual_installer

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.object(setup, "ROOT", root):
                inst = visual_installer.Installation(setup, headless=True)
                st = inst.status()
                self.assertIn(st["platform"], ("windows", "linux"))
                self.assertTrue(st["headless"])
                with patch.object(connections, "napcat_docker_status",
                                  return_value={"docker_available": True, "napcat_container": "running", "detail": "ok"}), \
                        patch.object(visual_installer.subprocess, "run") as subrun:
                    res = inst.launch_napcat_docker()
                self.assertTrue(res["ok"])
                self.assertEqual(res["state"], "exists_running")
                subrun.assert_not_called()

    def test_sanctum_onboarding_templates_preserve_markers_and_guides(self):
        deploy_dir = Path(setup.ROOT) / "deploy"
        vis = (deploy_dir / "visual_installer.html").read_text(encoding="utf-8")
        conn = (deploy_dir / "connection_form.html").read_text(encoding="utf-8")
        topo = (deploy_dir / "topology_form.html").read_text(encoding="utf-8")
        for marker in ("<!-- TOPOLOGY_FORM -->", "<!-- CONNECTION_FORM -->", 'id="model-provider"', 'id="submit"', 'id="copy-creds"'):
            self.assertIn(marker, vis)
        for marker in ('id="qq-mode"', 'id="qq-napcat-guide"', 'id="qq-tpl-gen"', 'window.QingyiQQ'):
            self.assertIn(marker, conn)
        for marker in ("data-deployment", "data-advanced-topology", "window.QingyiDeployment"):
            self.assertIn(marker, topo)
