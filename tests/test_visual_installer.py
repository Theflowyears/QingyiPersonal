from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import setup
from deploy.visual_installer import validate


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
