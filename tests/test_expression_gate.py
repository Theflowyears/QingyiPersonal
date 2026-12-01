# -*- coding: utf-8 -*-
"""C06 reviewed and direct expression authorization."""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bot"))

import expression_gate as eg
import expression_plan as ep

EMO = {"valence": 0.5, "arousal": 0.5, "control": 0.5, "attention": 0.1}


class GateTests(unittest.TestCase):
    def setUp(self):
        import affect_engine as ae
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "DATA_DIR": self.tmp.name,
            "PERSONA_DATA_DIR": os.path.join(self.tmp.name, "persona"),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        os.makedirs(os.path.join(self.tmp.name, "persona"), exist_ok=True)
        ae._reset_cache()
        self.addCleanup(ae._reset_cache)
        eg.invalidate()
        self.addCleanup(eg.invalidate)

    def _patch(self, granted, ready):
        return mock.patch.multiple(
            "ops_channel", stage3_signoff=lambda: {"granted": granted}), \
            mock.patch("phase_audit.audit_readiness",
                       return_value={"phase25": {"status": "review_ready" if ready else "blocked"}})

    def test_default_off_without_signoff(self):
        p1, p2 = self._patch(False, True)
        with p1, p2:
            g = eg.gate_status()
            self.assertFalse(g["active"])
            self.assertEqual(eg.tone_block(), "")

    def test_off_when_gates_not_ready(self):
        p1, p2 = self._patch(True, False)
        with p1, p2:
            self.assertFalse(eg.gate_status()["active"])
            self.assertEqual(eg.tone_block(), "")

    def test_on_only_with_signoff_and_ready(self):
        p1, p2 = self._patch(True, True)
        with p1, p2, mock.patch("emotion_shadow.live_state", return_value=(EMO, "")):
            g = eg.gate_status()
            self.assertTrue(g["active"])
            block = eg.tone_block()
            self.assertIn(eg.TONE_HEADER, block)
            self.assertIn("口吻温和", block)
            self.assertLess(len(block), 200)  # 有界

    def test_revoke_turns_off(self):
        p1, p2 = self._patch(True, True)
        with p1, p2, mock.patch("emotion_shadow.live_state", return_value=(EMO, "")):
            self.assertTrue(eg.gate_status()["active"])
        eg.invalidate()
        p1, p2 = self._patch(False, True)
        with p1, p2:
            self.assertFalse(eg.gate_status()["active"])
            self.assertEqual(eg.tone_block(), "")

    def test_direct_mode_skips_audit_and_revocation_is_visible_on_next_read(self):
        import ops_channel

        with tempfile.TemporaryDirectory() as data_dir, \
             mock.patch.dict(os.environ, {"DATA_DIR": data_dir}), \
             mock.patch("phase_audit.audit_readiness") as audit, \
             mock.patch("emotion_shadow.live_state", return_value=(EMO, "")):
            ops_channel.set_expression_authorization(True, "direct", by="owner")
            self.assertEqual(eg.reply_tone()[1], "emotion")
            ops_channel.set_expression_authorization(False, "direct", by="owner")
            self.assertEqual(eg.reply_tone(), ("", "surface"))
            audit.assert_not_called()

    def test_direct_mode_degrades_without_fabricating_emotion(self):
        with mock.patch("ops_channel.expression_authorization", return_value={"granted": True, "mode": "direct"}), \
             mock.patch("emotion_shadow.live_state", return_value=(None, "heartbeat_stale")):
            status = eg.gate_status()
            self.assertTrue(status["active"])
            self.assertEqual(status["reasons"], ["heartbeat_stale"])
            block, source = eg.reply_tone()
            self.assertEqual(source, "neutral")
            self.assertIn("平稳", block)

    def test_unreadable_authorization_cannot_enable_direct_mode(self):
        with mock.patch("ops_channel.expression_authorization", side_effect=ValueError):
            self.assertEqual(eg.gate_status()["reasons"], ["signoff_unreadable"])
            self.assertEqual(eg.reply_tone(), ("", "surface"))


class ToneDescriptorTests(unittest.TestCase):
    def test_absent_emotion_unavailable(self):
        self.assertFalse(ep.tone_descriptor({}, True)["available"])
        self.assertFalse(ep.tone_descriptor(None, True)["available"])

    def test_valid_emotion_bounded(self):
        t = ep.tone_descriptor(EMO, True)
        self.assertTrue(t["available"])
        self.assertFalse(t["calibrated"])
        self.assertEqual(set(t["descriptors"]), {"valence", "arousal", "control"})

    def test_continuity_fail_unavailable(self):
        self.assertFalse(ep.tone_descriptor(EMO, False)["available"])


class ShadowLockTests(unittest.TestCase):
    def test_gate_never_flips_shadow_expression_control(self):
        import emotion_shadow
        eg.invalidate()
        with tempfile.TemporaryDirectory() as data_dir, \
             mock.patch.dict(os.environ, {"DATA_DIR": data_dir,
                                          "PERSONA_DATA_DIR": os.path.join(data_dir, "persona")}), \
             mock.patch("ops_channel.stage3_signoff", return_value={"granted": True}), \
             mock.patch("phase_audit.audit_readiness",
                        return_value={"phase25": {"status": "review_ready"}}):
            eg.gate_status()
            eg.tone_block()
            self.assertFalse(emotion_shadow.status(limit=1)["expression_control"])


class ShadowPollLogTests(unittest.IsolatedAsyncioTestCase):
    async def test_poll_log_reflects_active_gate_without_flipping_shadow(self):
        import ceylan_runtime
        ceylan_runtime.poll_emotion_shadow._last_log = 0.0
        lines = []
        async def _noop_drain():
            return None

        with mock.patch("emotion_shadow.tick", return_value={"processed": 1, "cursor": 2, "batch": 1}), \
             mock.patch("ceylan_runtime.drain_valence_candidates", new=_noop_drain), \
             mock.patch("expression_gate.gate_status", return_value={"active": True, "mode": "direct", "source": "emotion"}), \
             mock.patch("builtins.print", side_effect=lambda *a, **kw: lines.append(" ".join(str(x) for x in a))):
            await ceylan_runtime.poll_emotion_shadow()
        self.assertTrue(any("gate=direct/emotion" in line for line in lines), lines)
        self.assertFalse(any("不接管表达与行动" in line for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
