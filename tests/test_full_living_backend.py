# -*- coding: utf-8 -*-
"""Regression suite for the unified living-persona backend:

- Per-person affect & affection relationship hints
- cognition_runtime live orchestrator (commitments, goals, M07, M08, L01-L03, G02-G04)
- Expression review permitting genuine first-person emotions while still blocking lecturing/mind-reading others
- Reply postprocess/guard preserving fresh HK life beats during normal turns
- Life line live Hong Kong moment rendering
"""
import asyncio
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
for p in (str(ROOT), str(BOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


class TestAffectPerPerson(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        import affect_engine
        import affection
        self.affect = affect_engine
        self.affection = affection
        self._env = mock.patch.dict(
            "os.environ",
            {
                "DATA_DIR": self._tmp.name,
                "PERSONA_DATA_DIR": str(Path(self._tmp.name) / "persona"),
            },
        )
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_per_person_attitude_distinguishes_speakers_without_leaking_score(self):
        now = 1_800_000_000.0
        self.affect.on_message(
            "滚吧真烦人闭嘴",
            session="group:900001",
            speaker_id="200001",
            speaker_nick="路人甲",
            addressed_to_self=True,
            is_master=False,
            now=now,
        )
        self.affect.on_message(
            "辛苦了，给你买了好吃的小点心，喜欢你",
            session="private:100001",
            speaker_id="100001",
            speaker_nick="阿林",
            addressed_to_self=True,
            is_master=True,
            now=now + 5,
        )

        with mock.patch.object(self.affection, "get", return_value=72), \
             mock.patch.object(self.affection, "tier", return_value="close"):
            hint_master = self.affect.relational_attitude_hint(
                "100001", "阿林", is_master=True, now=now + 10
            )
        with mock.patch.object(self.affection, "get", return_value=-18), \
             mock.patch.object(self.affection, "tier", return_value="cold"):
            hint_other = self.affect.relational_attitude_hint(
                "200001", "路人甲", is_master=False, now=now + 10
            )

        self.assertTrue(hint_master)
        self.assertTrue(hint_other)
        self.assertNotEqual(hint_master, hint_other)
        # Never leak raw integer affection scores in prompt guidance
        self.assertNotIn("72", hint_master)
        self.assertNotIn("-18", hint_other)
        self.assertIn("冷", hint_other)


class TestCognitionRuntime(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        persona_dir = Path(self._tmp.name) / "persona"
        persona_dir.mkdir(parents=True, exist_ok=True)
        self._env = mock.patch.dict(
            "os.environ",
            {"DATA_DIR": self._tmp.name, "PERSONA_DATA_DIR": str(persona_dir)},
        )
        self._env.start()
        self.addCleanup(self._env.stop)

        import self_model
        import persona_store
        self.sm = self_model
        conn = self_model._db()
        conn.close()
        self.addCleanup(persona_store._close_conn)

    def test_capture_lifecycle_and_outward_confirmation(self):
        import cognition_runtime
        import runtime_kernel_bridge

        now = 1_800_000_000.0
        ev_id = self.sm.record_event(
            "private_message",
            source="qq_private",
            session="private:100001",
            actor_qq="100001",
            topic_qq="BOT",
            payload={"text": "明天记得提醒我买电源线"},
            ts=now - 120,
        )
        cap = cognition_runtime.capture_turn_commitments_and_goals(
            "明天记得提醒我买电源线",
            "好啦我帮你记着，回头研究一下这型号怎么选",
            session="private:100001",
            speaker_id="100001",
            event_ids=[ev_id],
            now=now - 60,
        )
        self.assertEqual(cap["commitments"], 1)
        self.assertEqual(cap["goals"], 1)

        block = runtime_kernel_bridge.working_state_block("private:100001", now=now)
        self.assertIn("承诺", block)
        self.assertIn("目标", block)

        summary = cognition_runtime.run_lifecycle_once(now=now)
        self.assertIn("episodes", summary)
        self.assertIn("attention_entries", summary)
        live_file = Path(self._tmp.name) / "persona" / "cognition_live.json"
        self.assertTrue(live_file.is_file())

        with mock.patch(
            "ops_channel.outward_release_authorization",
            return_value={"granted": {"private_dm": {"by": "ops", "at": now - 10}}, "revoked": []},
        ):
            res = cognition_runtime.record_outward_action(
                "friend_dm",
                "private_dm",
                recipient_qq="100001",
                topic="电源线提醒",
                reason="履约提醒",
                evidence=[ev_id],
                receipt={"retcode": 0, "message_id": "m1"},
                friends=[{"user_id": "100001", "nickname": "阿林"}],
                now=now,
            )
        self.assertEqual(res["result"], "sent")


class TestExpressionAndLifePreservation(unittest.TestCase):
    def test_expression_review_allows_self_emotion_blocks_other_mindreading(self):
        import expression_review

        # Genuine first-person irritation must NOT be falsely flagged as mind-reading others
        _, self_why = expression_review.score("本鱼气死了，今天真是有点委屈。", "阿林：今天怎么样")
        self.assertNotIn("断言情绪", self_why)

        # Mind-reading / mocking another speaker MUST still be caught
        _, other_why = expression_review.score("笨蛋主人，这点小场面就慌成这样？", "主人：有点紧张")
        self.assertIn("断言情绪", other_why)

    def test_reply_postprocess_keeps_today_real_life_experience(self):
        import reply_postprocess

        sample_life = {
            "event_id": "ev-life-1",
            "source": "persona_frame",
            "session": "self:life",
            "allows": ["self_experience"],
            "fact": "下午打开机柜旁的小窗透气",
        }

        async def _dummy_call(*_a, **_kw):
            return ""

        with mock.patch("life_line.supports", return_value=[sample_life]), \
             mock.patch("self_correct.audit", side_effect=lambda ans, *_a, **_kw: (ans, [])), \
             mock.patch("reply_review.repair_claims", side_effect=lambda ans, *_a, **_kw: ans), \
             mock.patch("reply_review.repair_transcript", side_effect=lambda ans, *_a, **_kw: ans), \
             mock.patch("reply_review.novel_answer", side_effect=lambda ans, *_a, **_kw: ans):
            ans, trace = asyncio.run(
                reply_postprocess.run(
                    "下午打开机柜旁的小窗透气，这会儿凉快不少。",
                    {
                        "text": "下午在干嘛呀",
                        "history": [],
                        "session": "private:100001",
                        "speaker_id": "100001",
                        "self_ask": None,
                        "call_model": _dummy_call,
                        "max_llm_rewrites": 0,
                    },
                )
            )
        self.assertIn("小窗透气", ans)

    def test_render_living_snippet_returns_hk_present_moment(self):
        import life_line

        hk = ZoneInfo("Asia/Hong_Kong")
        now_dt = datetime(2026, 11, 30, 15, 30, tzinfo=hk)
        with mock.patch("home_context.enabled", return_value=True), \
             mock.patch("life_line.get_ambient_weather", return_value={"summary": "香港 23℃，多云微风。"}), \
             mock.patch("life_line.fresh_topic_candidates", return_value=[{"kind": "routine", "text": "机柜边顺手倒了杯温水"}]):
            snip = life_line.render_living_snippet("private:100001", now=now_dt, max_chars=140)
        self.assertIn("15:30", snip)
        self.assertIn("23℃", snip)
        self.assertIn("温水", snip)


if __name__ == "__main__":
    unittest.main()
