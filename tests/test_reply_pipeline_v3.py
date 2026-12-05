"""Regression tests for V3 unified reply policy, postprocess budget, and delivery pipeline."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import direct_chat          # noqa: E402
import qq_openclaw_bridge as b  # noqa: E402
import reply_delivery       # noqa: E402
import reply_policy         # noqa: E402
import reply_postprocess    # noqa: E402


class ReplyPolicyTests(unittest.TestCase):
    def test_recovery_wordings_are_in_character_and_degraded_detected(self):
        for kind in ("network_error", "direct_error", "direct_unanswered", "unsupported_experience"):
            line = reply_policy.recover(kind)
            self.assertTrue(line)
            self.assertNotIn("TypeError", line)
            self.assertNotIn("Exception", line)
            self.assertNotIn("模型", line)
            self.assertTrue(reply_policy.is_degraded_reply(line), line)

        self.assertTrue(b.is_bad_periodic_answer("吾一时失语，未得佳答。"))
        self.assertTrue(reply_policy.is_degraded_reply("唔…我脑子突然卡壳了，你再说一遍嘛"))
        self.assertFalse(reply_policy.is_degraded_reply("今天维港风挺舒服的。"))
        self.assertIn("没算成", reply_policy.recover("owed_failed", intent="divine"))

    def test_finalize_reply_never_drops_directed_questions(self):
        txt, out = reply_policy.finalize_reply("[[沉默]]", directed=True, is_question=True)
        self.assertEqual(out, "recovered")
        self.assertEqual(txt, reply_policy.DIRECT_UNANSWERED)

        txt2, out2 = reply_policy.finalize_reply("[[沉默]]", directed=False, is_question=False)
        self.assertEqual(out2, "silence")
        self.assertEqual(txt2, "[[沉默]]")

        txt3, out3 = reply_policy.finalize_reply("", is_private=True, allow_silence=False)
        self.assertEqual(out3, "recovered")
        self.assertEqual(txt3, reply_policy.EMPTY_PRIVATE)


class ReplyPostprocessTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_rewrite_budget_caps_llm_calls_to_one(self):
        llm_calls = []

        async def fake_model(msgs, **kw):
            llm_calls.append(msgs)
            return "我刚查过今天天气晴。"

        async def fake_novel(ans, text, prev, msgs, **kw):
            llm_calls.append(("novel", ans))
            return "换个说法：" + ans

        # First draft triggers transcript echo (same as user text -> Priority 2 invokes LLM once)
        # Budget=1 means novel_answer & expression_review MUST NOT cascade another LLM rewrite.
        out, trace = await reply_postprocess.run(
            "你昨天是不是偷偷吃独食了啊",
            {
                "text": "你昨天是不是偷偷吃独食了啊",
                "messages": [{"role": "user", "content": "你昨天是不是偷偷吃独食了啊"}],
                "injected": "",
                "history": [],
                "group_id": "1001",
                "speaker_id": "2002",
                "speaker_nick": "群友",
                "session": "group:1001",
                "dialogue_state": {},
                "directed": True,
                "long_output": False,
                "task_now": False,
                "image_urls": (),
                "sent_before": (),
                "recent_human": ["你昨天是不是偷偷吃独食了啊"],
                "speaker_names": {"群友"},
                "call_model": fake_model,
                "novel_fn": fake_novel,
                "is_question_fn": lambda t: True,
                "build_group_recent_fn": lambda gid, limit=30: "[10:00] 群友: 你昨天是不是偷偷吃独食了啊",
                "max_llm_rewrites": 1,
            },
        )
        self.assertEqual(out, "我刚查过今天天气晴。")
        self.assertEqual(len(llm_calls), 1)
        self.assertEqual(trace["llm_rewrites"], 1)

    async def test_guard_exceptions_fail_open_without_crashing(self):
        def boom_fix(*args, **kwargs):
            raise RuntimeError("boom")

        out, _ = await reply_postprocess.run(
            "香港今晚吹海风，挺凉快的。",
            {
                "text": "今晚冷吗",
                "messages": [],
                "injected": "",
                "history": [],
                "directed": True,
                "long_output": False,
                "task_now": False,
                "fix_inversion_fn": boom_fix,
                "scrub_tail_fn": boom_fix,
                "is_placeholder_fn": lambda t: False,
                "is_question_fn": lambda t: True,
            },
        )
        self.assertEqual(out, "香港今晚吹海风，挺凉快的。")


class ReplyDeliveryAndIsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="v3_pipe_")
        self._old_data = os.environ.get("DATA_DIR")
        os.environ["DATA_DIR"] = self.dir

    def tearDown(self):
        if self._old_data is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = self._old_data
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_prepare_outbound_text_uniform_and_preserves_long_code(self):
        code = "def f():\n    return 42"
        res_long = reply_delivery.prepare_outbound_text(
            code, channel="private", reply_profile="long"
        )
        self.assertTrue(res_long["ok"])
        self.assertEqual(res_long["text"], code)

        res_dup = reply_delivery.prepare_outbound_text(
            "你好呀", channel="group", already_delivered_fn=lambda t: True, report=False
        )
        self.assertFalse(res_dup["ok"])
        self.assertEqual(res_dup["reason"], "duplicate")

        res_rep = reply_delivery.prepare_outbound_text(
            "你好呀", channel="group", already_delivered_fn=lambda t: True, report=True
        )
        self.assertTrue(res_rep["ok"])

        # Direct-chat fail_reply stores structured error without leaking TypeError to user text
        snap0 = direct_chat.enqueue_user_message("测试报错文案")
        claimed = direct_chat.take_pending(limit=1)
        req_id = (claimed[0]["id"] if claimed else (snap0.get("request_id") or ""))
        direct_chat.fail_reply(req_id, "TypeError", msg_id=snap0.get("msg_id", ""))
        msgs = direct_chat.snapshot()["messages"]
        assistant_msgs = [m for m in msgs if m["role"] == "assistant"]
        self.assertTrue(assistant_msgs)
        self.assertNotIn("TypeError", assistant_msgs[-1]["text"])
        self.assertNotIn("小状况", assistant_msgs[-1]["text"])
        self.assertEqual(assistant_msgs[-1]["text"], reply_policy.DIRECT_ERROR)

    async def test_ask_openclaw_survives_optional_context_failures(self):
        key = "private-user-880011"
        b.histories.pop(key, None)
        self.addCleanup(b.histories.pop, key, None)

        async def stub_llm(msgs, **kw):
            return "嗯，我在港岛这边吹风呢。"

        with patch.object(b, "call_openclaw", side_effect=stub_llm), \
                patch.object(b, "save_histories"), \
                patch("member_memory.roster", side_effect=RuntimeError("db corrupt")), \
                patch("knowledge_base.build_block", side_effect=RuntimeError("kb down")), \
                patch("memory_runtime.recall_for_turn", side_effect=RuntimeError("mem down")), \
                patch("life_line.render_ambient_block", side_effect=RuntimeError("amb down")):
            ans = await b.ask_openclaw(key, "今晚干嘛呀？", speaker_id="880011", speaker_nick="测试")
        self.assertIn("港岛", ans)

    async def test_latency_breakdown_reports_model_slot_wait_separately(self):
        import asyncio
        import contextlib
        import io
        import json
        import time
        import ceylan_runtime
        import reply_latency

        slot = asyncio.Semaphore(0)

        @ceylan_runtime.limit_model
        async def model():
            return "正文"

        with patch.object(ceylan_runtime, "MODEL_LIMIT", slot), \
                reply_latency.track("group:123") as timing, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            timing.preparation_started = timing.arrival
            token = reply_latency.model_timing.set(timing)
            start = time.monotonic()
            try:
                asyncio.get_running_loop().call_later(0.01, slot.release)
                self.assertEqual(await model(), "正文")
            finally:
                reply_latency.model_timing.reset(token)
            timing.ready_at = time.monotonic()
            timing.model = timing.ready_at - start
            reply_latency.full_receipt("group", timing.arrival, "accepted")
        event = json.loads(output.getvalue().splitlines()[-1].split(" ", 1)[1])
        self.assertGreater(event["model_queue_ms"], 0)
        self.assertLessEqual(event["generate_ms"], event["total_ms"])
        self.assertEqual(event["trace_id"], timing.trace_id)
        self.assertNotIn("123", event.values())

    async def test_named_recall_searches_the_question_once_without_previous_topic_terms(self):
        key = "private-user-880013"
        self.addCleanup(b.histories.pop, key, None)
        self.addCleanup(b._PENDING_DELIVERIES.pop, key, None)
        text = "你还记得我提过冰可乐吗？"
        with (
            patch.object(b, "build_recall_query", return_value=text + " 上一轮在聊书架"),
            patch.object(b, "call_openclaw", return_value="记得啊，你提过冰可乐。"),
            patch.object(b, "save_histories"),
            patch("memory_runtime.recall_for_turn", return_value={"status": "not_found"}) as recall,
        ):
            await b.ask_openclaw(key, text, speaker_id="880013", speaker_nick="测试")
        recall.assert_called_once()
        self.assertEqual((key, text), recall.call_args.args)
        self.assertTrue(recall.call_args.kwargs["explicit"])

    async def test_grounded_named_recall_uses_local_evidence_if_model_fails(self):
        key = "private-user-880014"
        self.addCleanup(b.histories.pop, key, None)
        self.addCleanup(b._PENDING_DELIVERIES.pop, key, None)
        selected = [{"id": "test", "kind": "reported", "source": "memory_runtime", "same_speaker": True,
                     "root_source_ids": ["old-event"], "text": "我以前提过冰可乐。"}]
        with (
            patch.object(b, "call_openclaw", return_value=reply_policy.NETWORK_ERROR) as model,
            patch.object(b, "save_histories"),
            patch("memory_runtime.recall_for_turn", return_value={"status": "sufficient", "selected": selected}),
        ):
            result = await b.ask_openclaw(key, "你还记得我提过冰可乐吗？", speaker_id="880014", speaker_nick="测试")
        self.assertEqual("记得呀，你提过冰可乐。", result)
        model.assert_awaited_once()

    async def test_expired_chat_uses_ingress_budget_before_calling_model(self):
        import time
        import reply_latency

        key = "private-user-880012"
        self.addCleanup(b.histories.pop, key, None)
        with patch.object(b, "call_openclaw", return_value="这次不应调用") as model, \
                reply_latency.track("chat", time.monotonic() - 4):
            answer = await b.ask_openclaw(key, "今天在收拾书架。", speaker_id="880012", speaker_nick="测试")
        self.assertTrue(reply_policy.is_degraded_reply(answer))
        model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
