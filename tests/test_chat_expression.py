from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))

import chat_expression as expression
import reply_postprocess
import style_engine
import tingxian
from tingxian import hosted_reply
from tingxian.style_index import RANK, WIDTH, StyleIndex, save_portable


class ConversationStyleTests(unittest.IsolatedAsyncioTestCase):
    def test_hosted_pack_uses_safe_alternate_and_preserves_legacy_reply(self):
        with patch.object(hosted_reply, "_style_index", return_value=None):
            draft = '{"a":"我上次忘词了。","b":"你停了一拍，又接上了啊。"}'
            self.assertEqual("你停了一拍，又接上了啊。",
                             hosted_reply.choose_reply(draft, "刚才差点忘词。", (), (), []))
            self.assertEqual("", hosted_reply.choose_reply('{"a":"还没说完', "嗯", (), (), []))
            self.assertEqual("那你说吧，我听着呢。",
                             hosted_reply.choose_reply("那你说吧，我听着呢。", "嗯", (), (), []))
            self.assertEqual("", hosted_reply.choose_reply("我上次忘词了。", "刚才差点忘词。", (), (), []))
            self.assertEqual("那你说吧，我听着呢。", hosted_reply.choose_reply(
                '{"b":"[[查:这个不该执行]]","a":"那你说吧，我听着呢。"}', "嗯", (), (), []))
            self.assertEqual("[[沉默]]", hosted_reply.choose_reply("[[沉默]]", "嗯", (), (), []))

    def test_plain_candidate_labels_are_not_delivered_as_chat(self):
        from tingxian.candidates import read_reply

        self.assertEqual(["嗯，知道了。", "你慢慢说。"], read_reply("a 嗯，知道了。\nb 你慢慢说。"))
        self.assertEqual(["嗯，知道了。"], read_reply("A. 嗯，知道了。\nB"))
        self.assertEqual(["a cat"], read_reply("a cat"))
        self.assertEqual(["嗯，知道了。", "你慢慢说。"],
                         read_reply('[{"a":"嗯，知道了。"},{"b":"你慢慢说。"}]'))
        self.assertEqual([], read_reply('[{"a":"嗯，知道了。"},{"a":"重复"}]'))
        with patch.object(hosted_reply, "_style_index", return_value=None):
            self.assertEqual("你停了一拍，又接上了啊。", hosted_reply.choose_reply(
                "a 我上次忘词了。\nb 你停了一拍，又接上了啊。", "刚才差点忘词。", (), (), [],
            ))

    def test_group_candidate_context_stays_with_same_speaker_and_old_events(self):
        rows = [
            {"seq": 1, "user_id": "1", "text": "先听我说"},
            {"seq": 2, "user_id": "2", "text": "先别给我建议"},
            {"seq": 3, "user_id": "1", "text": "这就是我刚说的"},
            {"seq": 4, "user_id": "1", "text": "晚来的补充"},
        ]
        self.assertEqual(("先听我说",), hosted_reply.group_speaker_turns(rows, "1", 3))
        self.assertEqual(("先别给我建议",), hosted_reply.group_speaker_turns(rows, "2", 3))
        self.assertEqual((), hosted_reply.group_speaker_turns(rows, "1", None))

    def test_hosted_style_index_requires_no_numpy(self):
        import struct
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "index.gz"
            row = struct.pack("<f", 1.0) * RANK
            save_portable(path, row * WIDTH, row * WIDTH)
            index = StyleIndex.load(path)
        self.assertAlmostEqual(1.0, index.score("拿到了。", "可算拿到了呀。"))
        self.assertEqual(0.0, index.score("", "可算拿到了呀。"))

    async def test_novelty_guard_allows_user_requested_recap_with_same_speaker_evidence(self):
        from unittest.mock import AsyncMock
        user = "你还记得哪只醒着吗？"
        answer = "澄澄在纸袋里，橘子在睡觉。"
        do_not_repeat = AsyncMock(return_value="[[沉默]]")
        source = ["是澄澄在纸袋里。橘子在睡觉。"]
        kwargs = {"directed":True, "text":user, "novel_fn":do_not_repeat, "ordinary_chat":True}
        verified, _ = await reply_postprocess.run(answer,{**kwargs,"expression_user_turns":source})
        self.assertEqual(answer,verified)
        do_not_repeat.assert_not_called()
        await reply_postprocess.run(answer,kwargs)
        do_not_repeat.assert_awaited_once()
        inferred = "澄澄在纸袋里，那肯定是醒着的啊。"
        fixed, trace = await reply_postprocess.run(inferred,{**kwargs,"expression_user_turns":source})
        self.assertEqual("澄澄在纸袋里。",fixed)
        self.assertIn("tingxian:unsupported_state_inference",trace["guards"])
        do_not_repeat.reset_mock()
        for draft in ("澄澄醒着呀，橘子不是都在睡觉了嘛。", "知道橘子在睡觉，那醒着的应该是澄澄吧？",
                      "那醒着的……是你心里的那只吗？"):
            fixed, trace = await reply_postprocess.run(draft, {**kwargs, "expression_user_turns": source})
            self.assertEqual("我只记得澄澄在纸袋里，橘子在睡觉。", fixed)
            self.assertIn("tingxian:grounded_state_recap", trace["guards"])
        do_not_repeat.assert_not_called()
    async def test_listening_request_edits_the_shared_postprocessor_without_a_model_call(self):
        current = "一下午就弄完三张表。"
        frame = tingxian.interpret_turn(current, ["先听我说就好。"])
        self.assertIn("接一句陈述", tingxian.planning_hint(frame))
        draft = "一下午都搭进去了啊。后来怎么弄的？"
        revised, trace = await reply_postprocess.run(draft, {
            "text": current, "ordinary_chat": True, "expression_frame": frame,
        })
        self.assertEqual("一下午都搭进去了啊。", revised)
        self.assertIn("tingxian:declined_question", trace["guards"])
        self.assertEqual(0, trace["llm_rewrites"])
        for followup in ("快说，那日期有什么讲究？", "封面上那行字，是不是写得很潦草？"):
            revised, trace = await reply_postprocess.run("行，我不插嘴了。" + followup, {
                "text": "小深，先听我说就好，唱片封面上还有她写的日期。", "ordinary_chat": True,
            })
            self.assertEqual("行，我不插嘴了。", revised)
            self.assertIn("tingxian:declined_question", trace["guards"])
    def test_example_belongs_to_the_turn(self):
        a = expression.turn_hint("我排错队了", [])
        self.assertIn("本轮接话参考", a)
        self.assertNotIn("钥匙", a)
        self.assertNotIn("／", a)
        self.assertNotEqual(a, expression.turn_hint("夸夸我", []))
        self.assertEqual("", expression.turn_hint("我在整理书架", []))
        self.assertEqual("", expression.turn_hint("用比喻形容我排错队了", []))
        self.assertIn("本轮接话参考", expression.turn_hint("你猜", []))
        with patch.object(style_engine._pool, "sample", side_effect=AssertionError):
            self.assertNotIn("本轮接话参考", style_engine.build_style_block(mode="chat"))

    def test_detects_reaction_across_wording_within_supplied_history_only(self):
        old = ["来抱一下", "给你一个抱抱"]
        self.assertIn("拥抱", expression.turn_hint("唉", old))
        for history in ([], old[:1], old + ["甲", "乙", "丙", "丁"]):
            self.assertNotIn("拥抱", expression.turn_hint("唉", history))
        self.assertNotIn("拥抱", expression.turn_hint("再抱抱我", old))
        self.assertIn("平等地聊", expression.turn_hint("分我半个了", ["你这孩子。"]))
        self.assertEqual("", expression.turn_hint("分我半个了", ["是个孩子。"]))
        for reasons, history in (("比喻", ["你一来我心里像开了花", "你就像小太阳。"]),
                                 ("提问", ["忙完了？", "后来呢？"])):
            self.assertIn(reasons, expression.turn_hint("嗯", history))

    async def test_only_trims_an_independent_recurrent_stock_tail(self):
        old = ["抱一下", "给你个抱抱"]
        draft = "周六才开门。抱抱你。"
        for ordinary, request, source, expected in (
            (True, "嗯", draft, "周六才开门。"),
            (False, "嗯", draft, draft),
            (True, "嗯", "八遍啊，真的好累。我抱抱你。", "八遍啊，真的好累。"),
            (True, "抱抱我", draft, draft),
            (True, "照着说", draft, draft),
            (True, "嗯", "抱抱你。", "抱抱你。"),
            (True, "嗯", "周六才开门。我答应你。", "周六才开门。我答应你。"),
            (True, "嗯", "她说“抱抱你。”", "她说“抱抱你。”"),
        ):
            with self.subTest(request=request, source=source, ordinary=ordinary):
                out, trace = await reply_postprocess.run(source, {
                    "ordinary_chat": ordinary, "text": request, "sent_before": old,
                })
                self.assertEqual(out, expected)
                self.assertEqual(trace["llm_rewrites"], 0)

    def test_strip_only_cliche_comparisons_in_repeated_pattern(self):
        history = ["你就像小太阳。", "心里像开花了。"]
        line = "明天九点。你就像我的小太阳。"
        self.assertEqual(expression.trim_stock_tail(line, "嗯", history), "明天九点。")
        for source, user in ((line, "能打个比方吗"), ("像七点，但我不确定。", "嗯"),
                             ("你眼里我像什么？", "嗯"), ("不对。接口就像插座。", "嗯")):
            self.assertEqual(source, expression.trim_stock_tail(source, user, history))

    async def test_semantic_correction_and_full_delivery_accounting(self):
        import reply_latency
        current = "我说反了，是大半个给我。"
        draft = "哦，她给你留了一半。"
        revised, trace = await reply_postprocess.run(draft, {"text":current, "ordinary_chat":True})
        self.assertEqual(revised,"哦，她给你留了大半个。")
        self.assertIn("tingxian:correct_recipient_quantity", trace["guards"])
        self.assertFalse(reply_latency.full_receipt("private", 4, "degraded", now=5))
        self.assertFalse(reply_latency.full_receipt("private", 4, "accepted", now=7.01))
        self.assertTrue(reply_latency.full_receipt("private", 4, "accepted", now=7))

    async def test_qq_full_receipt_uses_each_acknowledged_wire_body(self):
        from unittest.mock import AsyncMock
        import conversation_delivery
        import reply_latency

        send = AsyncMock(return_value={"status": "ok", "retcode": 0})
        scope = "group:123"
        expected = "前半。后半。"
        plan = {"text": expected}
        for suffix, degraded, outcome in (("后半。", False, "accepted"), ("被清理过。", False, "unverified_content"),
                                          ("后半。", True, "degraded")):
            with patch.object(conversation_delivery.self_model, "prepare_outbox"), \
                    patch.object(conversation_delivery.self_model, "claim_outbox", return_value=True), \
                    patch.object(conversation_delivery.self_model, "record_outbox_receipt"), \
                    patch.object(reply_latency, "accepted"), patch.object(reply_latency, "full_receipt") as receipt, \
                    reply_latency.track(scope):
                reply_latency.current().expected = expected
                reply_latency.current().degraded = degraded
                for index, body in enumerate(("前半。", suffix)):
                    await conversation_delivery.submit(send, "send_group_msg", {"message": body}, scope,
                                                       ["event"], part=index, parts=2, delivery_payload=plan)
                    if index == 0:
                        receipt.assert_not_called()
                receipt.assert_called_once()
                self.assertEqual(outcome, receipt.call_args.args[2])

    async def test_repo_style_index_and_directed_group_candidate_fallback(self):
        from unittest.mock import AsyncMock
        import io
        from contextlib import redirect_stdout

        idx = hosted_reply._style_index()
        self.assertIsNotNone(idx)
        buf = io.StringIO()
        with redirect_stdout(buf):
            picked = hosted_reply.choose_reply(
                '{"a":"今天折腾好久啊。","b":"辛苦啦，先歇口气吧。"}',
                "小深，今天好累", (), (), [],
            )
        self.assertIn(picked, ("今天折腾好久啊。", "辛苦啦，先歇口气吧。"))
        self.assertIn("corpus=1", buf.getvalue())

        call_model = AsyncMock(return_value="忙了一天了吧，先喝口水歇会儿。")
        msgs = [{"role": "user", "content": "小深，今天好累"}]
        out, trace = await reply_postprocess.run("", {
            "text": "小深，今天好累",
            "group_id": "123",
            "directed": True,
            "candidate_mode": True,
            "messages": msgs,
            "call_model": call_model,
        })
        self.assertEqual("忙了一天了吧，先喝口水歇会儿。", out)
        self.assertEqual(1, trace["llm_rewrites"])
        call_model.assert_awaited_once()

        undirected_call = AsyncMock(return_value="不该调用")
        out2, trace2 = await reply_postprocess.run("", {
            "text": "今天好累",
            "group_id": "123",
            "directed": False,
            "candidate_mode": True,
            "messages": [{"role": "user", "content": "今天好累"}],
            "call_model": undirected_call,
        })
        self.assertEqual("", out2)
        self.assertEqual("silence", trace2["outcome"])
        undirected_call.assert_not_awaited()

    async def test_personalized_fallbacks_and_affection_warmth_and_group_guard(self):
        import os
        import tempfile
        import affection
        import reply_policy
        from unittest.mock import AsyncMock

        # 1. Personalized fallback varies without repeating and remains marked degraded
        seen = []
        for _ in range(4):
            line = reply_policy.personalize_fallback(reply_policy.NETWORK_ERROR, scope="test-scope")
            self.assertNotEqual(line, reply_policy.NETWORK_ERROR)
            self.assertTrue(reply_policy.is_degraded_reply(line))
            if seen:
                self.assertNotEqual(line, seen[-1])
            seen.append(line)

        exp = reply_policy.personalize_fallback(reply_policy.UNSUPPORTED_EXPERIENCE, scope="test-exp")
        self.assertNotEqual(exp, reply_policy.UNSUPPORTED_EXPERIENCE)
        self.assertTrue(reply_policy.is_degraded_reply(exp))

        # 2. Unsolicited group chime-in turns guard_experience degradation into [[沉默]]
        with patch("reply_review.guard_experience", return_value=reply_policy.UNSUPPORTED_EXPERIENCE):
            out_s, trace_s = await reply_postprocess.run("我刚才尝了一口。", {
                "text": "好好吃",
                "group_id": "999",
                "directed": False,
                "messages": [{"role": "user", "content": "好好吃"}],
            })
        self.assertEqual("[[沉默]]", out_s)
        self.assertEqual("silence", trace_s["outcome"])
        self.assertIn("guard_experience_silence", trace_s["guards"])

        # 3. Expanded affection keywords + daily interaction warmth drip
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            old = os.environ.get("DATA_DIR")
            os.environ["DATA_DIR"] = tmp
            try:
                affection._cd["data"] = None
                d, note = affection.judge_and_bump("5551", "小深现在好聪明呀")
                self.assertEqual(2.0, d)
                self.assertIn("夸她", note)
                for _ in range(4):
                    self.assertEqual(0.0, affection.record_interaction("5551", directed=True))
                self.assertEqual(1.0, affection.record_interaction("5551", directed=True))
                # Only once per day
                self.assertEqual(0.0, affection.record_interaction("5551", directed=True))
                self.assertEqual(3.0, affection.get("5551"))
            finally:
                if old is None:
                    os.environ.pop("DATA_DIR", None)
                else:
                    os.environ["DATA_DIR"] = old

    async def test_group_message_to_other_member_does_not_deduct_affection(self):
        import os
        import tempfile
        from unittest.mock import AsyncMock
        import affection
        import member_memory
        import qq_openclaw_bridge as b

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            old = os.environ.get("DATA_DIR")
            os.environ["DATA_DIR"] = tmp
            try:
                affection._cd["data"] = None
                affection.set_score("2001", 0)
                member_memory.PROFILE_FILE = os.path.join(tmp, "memory", "member_profiles.json")
                member_memory._cache.update({"data": None, "ts": 0.0})
                member_memory.set_call("9230", "2002", "五月")
                b.group_message_cache["9230"].clear()
                ev = {
                    "post_type": "message",
                    "message_type": "group",
                    "self_id": 999999,
                    "group_id": 9230,
                    "user_id": 2001,
                    "message_id": 101,
                    "time": 1796299000,
                    "sender": {"nickname": "小箱"},
                    "raw_message": "五月你是被热傻了吗",
                    "message": [{"type": "text", "data": {"text": "五月你是被热傻了吗"}}],
                }
                with patch.object(b, "schedule_auto_reply"), patch.object(b, "handle_admin_commands", AsyncMock(return_value=False)), \
                     patch.object(b, "handle_sticker_command", AsyncMock(return_value=False)):
                    await b.handle_group_message(None, ev)
                self.assertEqual(0.0, affection.get("2001"))
            finally:
                if old is None:
                    os.environ.pop("DATA_DIR", None)
                else:
                    os.environ["DATA_DIR"] = old
