"""Tests for backend-agnostic OneBot v11 transport layer and NapCat decoupling."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import onebot_transport as obt  # noqa: E402
import napcat_channel as nc      # noqa: E402
import login_probe as lp         # noqa: E402
import watchdog as wd            # noqa: E402


class OneBotTransportTests(unittest.TestCase):
    def test_group_address_reuses_segments_and_scans_history_only_for_replies(self):
        import onebot_message as message

        event = {"message": "[CQ:at,qq=8]你好", "self_id": 8}
        segments = obt.message_segments(event)
        with patch.object(message, "message_segments", side_effect=AssertionError("parsed twice")):
            self.assertEqual((True, "你好", [], []), message.parse_message(event, segments=segments))
            # A non-reversible history would fail if the no-quote path scanned it.
            self.assertEqual((None, "", ["8"]), message.group_address(event, segments, iter(())))
            history = [{"message_id": "42", "is_bot": True}]
            event["source"] = {"id": "42"}
            self.assertEqual((42, "8", ["8"]), message.group_address(event, segments, history))

    def test_parse_ws_endpoint_and_redact(self):
        ep = obt.parse_ws_endpoint("wss://onebot.example.com:8443/ws?access_token=secret123&room=1")
        self.assertEqual(ep["scheme"], "wss")
        self.assertEqual(ep["host"], "onebot.example.com")
        self.assertEqual(ep["port"], 8443)
        redacted = obt.redact_ws_url(ep["url"])
        self.assertNotIn("secret123", redacted)
        self.assertIn("room=1", redacted)

    def test_ws_connect_kwargs_carries_bearer_token(self):
        class _FakeWSModern:
            @staticmethod
            def connect(uri, additional_headers=None, **kw):
                pass

        class _FakeWSLegacy:
            @staticmethod
            def connect(uri, extra_headers=None, **kw):
                pass

        cfg = {"access_token": "tok_abc"}
        kw1 = obt.ws_connect_kwargs(cfg, websockets_mod=_FakeWSModern)
        self.assertEqual(kw1["additional_headers"], {"Authorization": "Bearer tok_abc"})
        kw2 = obt.ws_connect_kwargs(cfg, websockets_mod=_FakeWSLegacy)
        self.assertEqual(kw2["extra_headers"], {"Authorization": "Bearer tok_abc"})

    def test_channel_metrics_and_rx_tracking(self):
        class _DummyWS:
            async def send(self, _):
                pass

        ch = nc.OneBotChannel()
        ch.reconnect_count = 3
        ch.bind(_DummyWS(), backend_name="Custom OneBot", endpoint="ws://127.0.0.1:8080")
        ch.feed({"post_type": "message"})
        m = ch.metrics()
        self.assertTrue(m["connected"])
        self.assertEqual(m["backend_name"], "Custom OneBot")
        self.assertEqual(m["endpoint"], "ws://127.0.0.1:8080")
        self.assertEqual(m["reconnect_count"], 3)
        self.assertIsNotNone(m["last_rx_age_sec"])
        ch.unbind()
        self.assertFalse(ch.connected)

    def test_login_probe_pure_onebot_mode_skips_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {
                "DATA_DIR": tmp,
                "ONEBOT_BACKEND_MODE": "onebot",
                "ONEBOT_BACKEND_NAME": "Lagrange.OneBot",
                "ONEBOT_WS": "ws://127.0.0.1:3999",
            }):
                with patch.object(lp, "STATE", Path(tmp) / "probe" / "state.json"), \
                     patch.object(lp, "EVENTS", Path(tmp) / "probe" / "events.jsonl"), \
                     patch.object(lp, "_sh", side_effect=AssertionError("docker must not be called in onebot mode")), \
                     patch.object(obt, "probe_onebot_ws", return_value={"ok": True, "user_id": "10001", "nickname": "Qingyi"}), \
                     patch.object(obt, "tcp_endpoint_open", return_value=True):
                    res = lp.check()
        self.assertTrue(res["online"])
        self.assertEqual(res["state"], "online")
        self.assertEqual(res["container"], "external-onebot")
        self.assertEqual(res["backend_name"], "Lagrange.OneBot")
        self.assertEqual(res["onebot_uid"], "10001")

    def test_watchdog_uses_configured_onebot_endpoint(self):
        seen = []

        def fake_port(port, host="127.0.0.1", timeout=3):
            seen.append((host, port))
            return True

        with patch.dict(os.environ, {
            "ONEBOT_WS": "ws://127.0.0.2:4123",
            "ONEBOT_BACKEND_MODE": "onebot",
            "ONEBOT_BACKEND_NAME": "GenericOB",
        }):
            with patch.object(wd, "_service_active", return_value=True), \
                 patch.object(wd, "_port_open", side_effect=fake_port), \
                 patch.object(wd, "_bot_connected_recently", return_value=(True, 1)), \
                 patch.object(wd, "_web_health", return_value={"local": {"ok": True, "status": 200}, "public": {"ok": True, "status": 200}}), \
                 patch.object(wd, "_probe_extra", return_value={}):
                st = wd.status()
        self.assertTrue(all(pair == ("127.0.0.2", 4123) for pair in seen))
        names = [c["name"] for c in st["checklist"]]
        self.assertIn("GenericOB 4123", names)
        self.assertIn("bot ↔ OneBot", names)


if __name__ == "__main__":
    unittest.main()
