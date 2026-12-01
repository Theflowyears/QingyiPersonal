# -*- coding: utf-8 -*-
"""Regression locks for real-time affect, emotion-driven outreach,
time-aware non-repeating group idle topics, and persona warmth.
"""
import json
import os
import sys
import tempfile
import unittest
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))

import affect_engine as ae
import expression_gate as eg
import life_line
import proactive_dm as pdm
import qq_openclaw_bridge as b
import reply_prompt

TZ = ZoneInfo("Asia/Hong_Kong")


class IsolatedAffectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.persona_dir = os.path.join(self.tmp.name, "persona")
        os.makedirs(self.persona_dir, exist_ok=True)
        self.env = patch.dict(os.environ, {
            "DATA_DIR": self.tmp.name,
            "PERSONA_DATA_DIR": self.persona_dir,
            "EMOTION_PROACTIVE_ENABLED": "1",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        ae._reset_cache()
        self.addCleanup(ae._reset_cache)

    def test_praise_and_warmth_drive_happy_and_shy(self):
        now = datetime(2026, 11, 30, 15, 0, tzinfo=TZ).timestamp()
        ae.on_message(
            "清漪真可爱，抱抱你",
            session="private:9001",
            speaker_id="9001",
            speaker_nick="主人",
            addressed_to_self=True,
            is_master=True,
            event_id="evt_warm_1",
            now=now,
        )
        aff = ae.current_affect(now=now + 5, scope="private:9001")
        self.assertEqual(aff["mood"], "shy")
        self.assertGreater(aff["valence"], 0.25)
        self.assertGreater(aff["intensity"], 0.3)
        self.assertEqual(aff["evidence_ids"], ["evt_warm_1"])

        # Excitement / happy on praise
        ae._reset_cache()
        if os.path.exists(ae._state_path()):
            os.unlink(ae._state_path())
        ae.on_message(
            "哈哈哈哈太好了！清漪你真棒，请你吃白米饭",
            session="group:333",
            speaker_id="8001",
            speaker_nick="群友甲",
            addressed_to_self=True,
            is_master=False,
            event_id="evt_joy_1",
            now=now,
        )
        aff2 = ae.current_affect(now=now + 5, scope="group:333")
        self.assertIn(aff2["mood"], ("happy", "excited"))
        self.assertGreater(aff2["valence"], 0.20)
        self.assertIn(aff2["plan_mood"], ("happy",))

    def test_insult_and_teasing_drive_angry_annoyed_and_sulking(self):
        now = datetime(2026, 11, 30, 16, 0, tzinfo=TZ).timestamp()
        ae.on_message(
            "肥鱼闭嘴，烦死了",
            session="group:333",
            speaker_id="8002",
            speaker_nick="阿甲",
            addressed_to_self=True,
            is_master=False,
            event_id="evt_ang_1",
            now=now,
        )
        aff = ae.current_affect(now=now + 5, scope="group:333")
        self.assertIn(aff["mood"], ("angry", "annoyed"))
        self.assertLess(aff["valence"], -0.20)
        self.assertGreater(aff["irritation"], 0.30)
        self.assertEqual(aff["plan_mood"], "annoyed")

        # Master cold/dismissive -> sulking
        ae._reset_cache()
        if os.path.exists(ae._state_path()):
            os.unlink(ae._state_path())
        ae.on_message(
            "不理你了，一边去",
            session="private:9001",
            speaker_id="9001",
            speaker_nick="主人",
            addressed_to_self=True,
            is_master=True,
            event_id="evt_sulk_1",
            now=now,
        )
        aff_s = ae.current_affect(now=now + 5, scope="private:9001")
        self.assertEqual(aff_s["mood"], "sulking")

    def test_indirect_quote_does_not_trigger_anger(self):
        now = datetime(2026, 11, 30, 16, 0, tzinfo=TZ).timestamp()
        res = ae.on_message(
            '他刚才在小说里说"闭嘴滚开"',
            session="group:333",
            speaker_id="8002",
            addressed_to_self=True,
            event_id="evt_quote_1",
            now=now,
        )
        self.assertIsNone(res)
        self.assertEqual(ae.current_affect(now=now + 5)["mood"], "calm")

    def test_decay_returns_to_calm_over_hours(self):
        now = datetime(2026, 11, 30, 14, 0, tzinfo=TZ).timestamp()
        ae.on_message(
            "闭嘴别烦我",
            session="group:333",
            speaker_id="8002",
            addressed_to_self=True,
            event_id="evt_dec_1",
            now=now,
        )
        self.assertIn(ae.current_affect(now=now + 10)["mood"], ("angry", "annoyed"))
        # After 4 hours exponential decay brings state back to calm
        later = ae.current_affect(now=now + 4 * 3600)
        self.assertEqual(later["mood"], "calm")
        self.assertLess(later["irritation"], 0.05)

    def test_outreach_impulse_respects_quiet_hours_and_consumes_once(self):
        # 19:00 HK time -> active daytime window
        day_ts = datetime(2026, 11, 30, 19, 0, tzinfo=TZ).timestamp()
        ae.on_message(
            "肥鱼闭嘴，烦死了",
            session="group:333",
            speaker_id="8002",
            speaker_nick="阿甲",
            addressed_to_self=True,
            is_master=False,
            event_id="evt_vent_1",
            now=day_ts,
        )
        # Quiet hour (02:00) must block outreach
        night_ts = datetime(2026, 11, 30, 2, 0, tzinfo=TZ).timestamp()
        self.assertIsNone(
            ae.pending_outreach_impulse(
                now=night_ts, master_ids=["9001"], friends=["8002"], scores={"8002": 30}
            )
        )

        # At 19:02 (2 min after group insult), vent to Master is triggered
        imp = pdm.decide_emotion_outreach(
            day_ts + 120, ["8002"], {"8002": 30}, master_ids=["9001"]
        )
        self.assertIsNotNone(imp)
        self.assertEqual(imp["target_uid"], "9001")
        self.assertTrue(imp["is_master"])
        self.assertEqual(imp["evidence_ids"], ["evt_vent_1"])

        # After sent, same trigger must not fire again and cooldown blocks immediate repeat
        ae.mark_outreach_sent(imp["impulse_id"], imp["target_uid"], now=day_ts + 125)
        self.assertIsNone(
            pdm.decide_emotion_outreach(
                day_ts + 180, ["8002"], {"8002": 30}, master_ids=["9001"]
            )
        )


class ExpressionGateAffectProjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.persona_dir = os.path.join(self.tmp.name, "persona")
        os.makedirs(self.persona_dir, exist_ok=True)
        self.env = patch.dict(os.environ, {
            "DATA_DIR": self.tmp.name,
            "PERSONA_DATA_DIR": self.persona_dir,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        ae._reset_cache()
        eg.invalidate()
        self.addCleanup(ae._reset_cache)
        self.addCleanup(eg.invalidate)

    def test_gate_projects_anger_and_joy_bounded_under_200_chars(self):
        import ops_channel
        ops_channel.set_expression_authorization(True, "direct", by="owner")
        now = datetime(2026, 11, 30, 19, 10, tzinfo=TZ).timestamp()
        shadow_emo = {"valence": 0.02, "arousal": 0.30, "control": 0.65, "attention": 0.01}

        ae.on_message(
            "肥鱼闭嘴，蠢死了",
            session="group:333",
            speaker_id="8002",
            speaker_nick="阿甲",
            addressed_to_self=True,
            event_id="e_a1",
            now=now,
        )
        with patch("emotion_shadow.live_state", return_value=(shadow_emo, "")):
            status = eg.gate_status(now=now + 2, scope="group:333")
            block = eg.tone_block(scope="group:333", now=now + 2)
        self.assertTrue(status["active"])
        self.assertEqual(status["source"], "emotion")
        self.assertEqual(status.get("mood"), "angry")
        self.assertIn("火", block)
        self.assertLess(len(block), 200)

        # Revoking signoff still cleanly turns off emotion tone
        ops_channel.set_expression_authorization(False, "direct", by="owner")
        self.assertEqual(eg.reply_tone(scope="group:333"), ("", "surface"))


class LifeLineAndIdleTopicTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.persona_dir = os.path.join(self.tmp.name, "persona")
        os.makedirs(self.persona_dir, exist_ok=True)
        self.env = patch.dict(os.environ, {
            "DATA_DIR": self.tmp.name,
            "PERSONA_DATA_DIR": self.persona_dir,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        life_line._LIVE_CACHE.clear()
        ae._reset_cache()
        self.addCleanup(life_line._LIVE_CACHE.clear)
        self.addCleanup(ae._reset_cache)

    def test_evening_never_picks_stale_afternoon_curtain_beat(self):
        # Record afternoon curtain event at 13:30 and evening event at 17:00
        at_1927 = datetime.now(TZ).replace(hour=19, minute=27, second=0, microsecond=0)
        t_aft = at_1927.replace(hour=13, minute=30).timestamp()
        t_eve = at_1927.replace(hour=17, minute=0).timestamp()
        life_line.record([
            {
                "beat": "afternoon",
                "at": t_aft,
                "kind": "routine",
                "text": "下午没什么事，把窗帘拉开，屋里亮了一点",
                "place": "阳台",
                "derived_from": [],
            },
            {
                "beat": "evening",
                "at": t_eve,
                "kind": "routine",
                "text": "天开始暗，街上的灯一盏一盏亮",
                "place": "阳台",
                "derived_from": [],
            },
        ])
        cands = life_line.fresh_topic_candidates("771234", now=at_1927)
        texts = [c["text"] for c in cands]
        self.assertFalse(any("窗帘" in t or "下午" in t for t in texts), texts)
        self.assertTrue(any("街上的灯" in t for t in texts), texts)

    async def test_idle_topic_consumes_material_and_blocks_paraphrase_repeats(self):
        t_eve = datetime.now(TZ).replace(hour=19, minute=0, second=0, microsecond=0)
        t_ts = t_eve.timestamp()
        life_line.record([
            {
                "beat": "evening",
                "at": t_ts,
                "kind": "routine",
                "text": "傍晚风里带了一点凉意，把阳台窗户顺手拉小了半截",
                "place": "阳台",
                "derived_from": [],
            },
        ])

        b.group_message_cache["777888"] = deque(
            [{"ts": t_ts - 4000, "user_id": "1001", "text": "先下了", "is_bot": False}]
        )
        self.addCleanup(b.group_message_cache.pop, "777888", None)

        seen_prompts = []

        async def mock_model(msgs, **kw):
            seen_prompts.append(msgs)
            return "刚把阳台窗户拉小了一半，晚上风吹进来还挺凉的。"

        fixed_now = t_eve.replace(minute=27)
        real_datetime = datetime

        class FixedDT(real_datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_now if tz else fixed_now.replace(tzinfo=None)

        with patch("datetime.datetime", FixedDT), \
             patch.object(b, "call_openclaw", side_effect=mock_model), \
             patch.object(b, "send_group_msg", new=AsyncMock(return_value=True)) as send_mock:
            ok1 = await b._start_topic_locked(object(), "777888")
            self.assertTrue(ok1)
            self.assertEqual(send_mock.await_count, 1)
            # System prompt must include real Qingyi persona, not empty prompt
            sys_txt = seen_prompts[0][0]["content"]
            self.assertIn(b.BOT_SELF_NAME, sys_txt)
            # User prompt includes current HK time
            self.assertIn("19:27", seen_prompts[0][1]["content"])

            # Second call with no new material stays silent instead of repeating!
            ok2 = await b._start_topic_locked(object(), "777888")
            self.assertFalse(ok2)

            # Even if a second fresh item appears, paraphrase of recent sentence is blocked!
            life_line.record([
                {
                    "beat": "ambient_weather:eve",
                    "at": t_ts + 60,
                    "kind": "ambient_weather",
                    "source": "observed",
                    "text": "香港现在约 22°C，吹和缓偏东风",
                    "place": "香港",
                    "derived_from": [],
                }
            ])
            life_line._LIVE_CACHE.clear()
            paraphrase_model = AsyncMock(return_value="刚才把阳台窗户拉小了半截，今晚风确实挺凉的。")
            with patch.object(b, "call_openclaw", paraphrase_model):
                ok3 = await b._start_topic_locked(object(), "777888")
                self.assertFalse(ok3)

    def test_local_events_filter_rejects_non_hk_headlines(self):
        # Mock web_search returning unrelated mainland city newspaper + real HK headline
        fake_res = {
            "ok": True,
            "results": [
                {"title": "今日临安 2026-11-30 版面", "snippet": "临安区本地消息"},
                {"title": "香港天文台料今晚部分时间多云", "snippet": "港岛风势较清劲"},
            ],
        }
        import asyncio
        import web_search
        with patch.object(web_search, "search", new=AsyncMock(return_value=fake_res)):
            items = asyncio.run(life_line.fetch_hk_local_events(None))
        self.assertFalse(any("临安" in x for x in items), items)
        self.assertTrue(any("香港" in x or "港岛" in x for x in items), items)


class PersonaAndConversationalRegressionTests(unittest.TestCase):
    def test_conversational_bootstrap_keeps_real_persona_and_warmth(self):
        boot = b.load_bootstrap_prompt(conversational=True)
        # Must NOT regress to GPT's 4-line stub when whale mode is active
        self.assertIn("成年", boot)
        self.assertIn(b.BOT_SELF_NAME, boot)
        with patch.object(b, "MASTER_QQ_IDS", {"999001"}):
            hint = b.build_addressee_hint("999001")
        self.assertIn("主人", hint)
        self.assertIn("边界", hint)

    def test_proactive_messages_accepts_mood_hint(self):
        msgs = reply_prompt.proactive_messages(
            "人设", kind="emotion",
            material={"起因": "群里被叫肥鱼"},
            mood_hint="有点生气",
        )
        self.assertIn("有点生气", msgs[0]["content"])
        self.assertIn("情绪", msgs[1]["content"])


if __name__ == "__main__":
    unittest.main()
