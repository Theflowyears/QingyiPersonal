"""回归锁：问她自己的经历时不许联网，也不许回「我查一下」。

线上现场（2026-11-17 21:10）：

    用户：宝宝你今天都干了些什么呀
    [本轮路由] waiting:search
    [私聊回复] 这个我查一下，等一下喵~
    [搜索] 她要查《宝宝你今天都干了些什么》

当天生活线里已经有 7 条记录，答案本来就在账本里。这条链上有三处错：
把「今天」当时效、把整句用户话当实体、指望公网给答案。

这里锁四件事：
    1. 自我经历/记忆类问句被识别，且不进入联网判定；
    2. 天气/新闻/显式查证仍然照常联网（不能因为修这个把该查的也挡了）；
    3. 提示块里带的是账本里的真实记录，没有记录时明说没有、并要求不要编；
    4. 等待话术每次换一句，不会连着两次一样。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOT = os.path.join(ROOT, "bot")
if BOT not in sys.path:
    sys.path.insert(0, BOT)


class SelfQueryClassify(unittest.TestCase):
    """判定矩阵：命中与不命中都要固定住，避免以后正则越改越宽。"""

    def setUp(self):
        import self_query
        self.sq = self_query

    def test_activity_questions_hit(self):
        for text in ("宝宝你今天都干了些什么呀", "你今天干了什么", "今天都干嘛了",
                     "你在干什么", "今天过得怎么样", "昨天都干了啥",
                     "这几天都在忙啥", "最近在忙什么", "今天忙不忙", "闲不闲"):
            self.assertIsNotNone(self.sq.classify(text), "漏判：" + text)

    def test_specific_day_parsed(self):
        import datetime
        from zoneinfo import ZoneInfo
        now = datetime.datetime(2026, 11, 17, 21, 30, tzinfo=ZoneInfo("Asia/Hong_Kong")).timestamp()
        got = self.sq.classify("11月15号那天你干嘛了", now=now)
        self.assertEqual("date", got["kind"])
        self.assertEqual((11, 15), (got["day"].month, got["day"].day))
        got2 = self.sq.classify("昨天都干了啥", now=now)
        self.assertEqual((2026, 11, 16), (got2["day"].year, got2["day"].month, got2["day"].day))
        # 「上个月17号」里没有「X月」的数字，曾退化成本月 17 号（即今天）
        got3 = self.sq.classify("上个月17号你干嘛了", now=now)
        self.assertEqual((2026, 10, 17), (got3["day"].year, got3["day"].month, got3["day"].day))

    def test_recall_and_future(self):
        self.assertEqual("recall", self.sq.classify("你还记得我们第一次说话吗")["kind"])
        self.assertEqual("recall", self.sq.classify("你对我最早的记忆是什么")["kind"])
        self.assertEqual("future", self.sq.classify("明天要干什么")["kind"])

    def test_world_facts_are_not_hijacked(self):
        for text in ("今天天气怎么样", "今天有什么新闻", "今天股价多少", "今天几号",
                     "帮我查一下明日方舟新活动", "这张图好看吗", "晚上好呀",
                     "我今天在公司被领导骂了"):
            self.assertIsNone(self.sq.classify(text), "误判：" + text)


class RoutingIntegration(unittest.TestCase):
    """接进 bridge 之后，路由判定本身要跟着变。"""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="selfq_route_")
        self._saved = {k: os.environ.get(k) for k in ("DATA_DIR", "PERSONA_DATA_DIR", "QQ_DRY_RUN")}
        os.environ["DATA_DIR"] = os.path.join(self.root, "data")
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.root, "data", "persona")
        os.environ["QQ_DRY_RUN"] = "1"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)
        import qq_openclaw_bridge as bridge
        self.bridge = bridge

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_self_question_does_not_search(self):
        for text in ("宝宝你今天都干了些什么呀", "你还记得我们第一次说话吗",
                     "昨天都干了啥"):
            self.assertFalse(self.bridge._should_web_search(text), "仍会联网：" + text)
            self.assertFalse(self.bridge._explicit_lookup(text))

    def test_real_lookups_still_search(self):
        self.assertTrue(self.bridge._should_web_search("今天天气怎么样"))
        self.assertTrue(self.bridge._explicit_lookup("帮我查一下明日方舟新活动"))


class CannedVariety(unittest.TestCase):
    def setUp(self):
        import canned_lines
        self.c = canned_lines
        self.c.reset()

    def tearDown(self):
        self.c.reset()

    def test_never_same_twice_in_a_row(self):
        got = [self.c.pick("lookup_search", "u1") for _ in range(6)]
        for a, b in zip(got, got[1:]):
            self.assertNotEqual(a, b, "连着两次同一句：" + str(got))
        self.assertGreater(len(set(got)), 3, "六次里只有不到四种说法：" + str(got))

    def test_sessions_are_independent(self):
        first = self.c.pick("lookup_divine", "a")
        self.assertIn(self.c.pick("lookup_divine", "b"), self.c.POOLS["lookup_divine"])
        self.assertTrue(first)


class LengthNotStarved(unittest.TestCase):
    """问她这一天时长度档不能被掷成「只说一句话」。

    线上实测：抽到 short 那一次，她回了「笨蛋，谁是你宝宝」——长度档把
    「讲述」压成了「一个词」，有记录也讲不出来。
    """

    def test_day_question_gets_room(self):
        import conversation_plan as cp
        for _ in range(20):
            plan = cp.plan("宝宝你今天都干了些什么呀", scene="private", talk_level=3)
            self.assertEqual("long", plan["length"], "长度档被压短了")

    def test_plain_chat_still_random(self):
        import conversation_plan as cp
        seen = {cp.plan("晚上好呀", scene="private", talk_level=3)["length"] for _ in range(40)}
        self.assertGreater(len(seen), 1, "普通闲聊不该被固定成同一档")


class AnswerBlock(unittest.TestCase):
    def test_named_recall_repairs_an_evasive_draft_only_with_current_speaker_evidence(self):
        from self_query import repair_mentioned_recall

        question = "你还记得我提过冰可乐吗？"
        evasive = "怎么突然问这个，想喝了？"
        item = {"text": "我喜欢冰可乐", "source": "memory_runtime", "kind": "reported",
                "root_source_ids": ["event-1"], "same_speaker": True}
        self.assertEqual("记得呀，你提过冰可乐。", repair_mentioned_recall(question, evasive, [item]))
        other = dict(item, same_speaker=False)
        self.assertEqual(evasive, repair_mentioned_recall(question, evasive, [other]))
        natural = "冰可乐嘛，当时说喜欢冰一点的。"
        self.assertEqual(natural, repair_mentioned_recall(question, natural, [item]))

    def test_recall_reads_the_prepared_evidence_instead_of_running_a_second_query(self):
        from unittest.mock import patch
        import self_query

        recalled = {"selected": [{"source": "memory_runtime"}], "text": "既往原话只渲染一次"}
        with patch("memory_runtime.recall_for_turn") as retrieve, \
             patch("life_line.recorded_days", return_value=[]):
            block = self_query.answer_block("你还记得我喜欢什么吗", session_id="group:7",
                                            speaker_id="9", recalled=recalled)
        retrieve.assert_not_called()
        self.assertIn("本轮主动召回材料", block)
        self.assertNotIn(recalled["text"], block)
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="selfq_block_")
        self._saved = {k: os.environ.get(k) for k in ("DATA_DIR", "PERSONA_DATA_DIR")}
        os.environ["DATA_DIR"] = os.path.join(self.root, "data")
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.root, "data", "persona")
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)
        import datetime
        from zoneinfo import ZoneInfo
        import life_line
        self.ll = life_line
        self.now = datetime.datetime(2026, 11, 17, 21, 30, tzinfo=ZoneInfo("Asia/Hong_Kong"))
        self.ll.record(self.ll.generate_day(now=self.now, interactions=9))

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_block_carries_real_records(self):
        import self_query
        block = self_query.answer_block("宝宝你今天都干了些什么呀", now=self.now.timestamp())
        self.assertIn("关于你自己", block)
        self.assertIn("不要联网", block)
        today = self.now.date()
        digest = self.ll.day_digest(today)
        self.assertTrue(digest, "先得有记录才谈得上取回")
        self.assertIn(digest[0][1][:8], block, "记录没进提示块")

    def test_life_derivations_stay_in_the_source_session(self):
        from unittest.mock import patch
        life = {"kind": "reading", "derived_from": ["e1"]}
        with patch("self_model.get_event", return_value={
            "session": "private-user-19", "visibility": "private",
        }), patch("self_model.evidence_valid", return_value=True):
            self.assertTrue(self.ll._visible_life(life, "private:19"))
            self.assertFalse(self.ll._visible_life(life, "private:20"))
            self.assertFalse(self.ll._visible_life(life, "group:19"))

    def test_empty_day_says_so_and_forbids_invention(self):
        import self_query
        block = self_query.answer_block("昨天都干了啥", now=self.now.timestamp())
        self.assertIn("没有留下记录", block)
        self.assertIn("不要编", block)

    def test_day_digest_is_date_scoped(self):
        import datetime
        today = self.now.date()
        self.assertTrue(self.ll.day_digest(today))
        older = today - datetime.timedelta(days=5)
        self.assertEqual([], self.ll.day_digest(older))


class EndToEndNoSearch(unittest.IsolatedAsyncioTestCase):
    """真跑 ask_openclaw：不许出现「查一下」，提示里要有她自己的记录。"""

    async def test_self_question_answered_from_memory(self):
        root = tempfile.mkdtemp(prefix="selfq_e2e_")
        saved = {k: os.environ.get(k) for k in
                 ("DATA_DIR", "PERSONA_DATA_DIR", "QQ_DRY_RUN")}
        os.environ["DATA_DIR"] = os.path.join(root, "data")
        os.environ["PERSONA_DATA_DIR"] = os.path.join(root, "data", "persona")
        os.environ["QQ_DRY_RUN"] = "1"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)
        try:
            import datetime
            from zoneinfo import ZoneInfo
            import life_line
            import qq_openclaw_bridge as bridge
            now = datetime.datetime(2026, 11, 17, 21, 30, tzinfo=ZoneInfo("Asia/Hong_Kong"))
            life_line.record(life_line.generate_day(now=now, interactions=9))

            seen = {}

            async def fake_call(msgs, **kw):
                seen["msgs"] = msgs
                return "今天就在机房待着，翻了翻监控，没什么大事。"

            original = bridge.call_openclaw
            bridge.call_openclaw = fake_call
            try:
                answer = await bridge.ask_openclaw(
                    "private:selfq1", "宝宝你今天都干了些什么呀",
                    speaker_id="1000000001", speaker_nick="铃兰")
            finally:
                bridge.call_openclaw = original

            self.assertEqual("今天就在机房待着，翻了翻监控，没什么大事。", answer)
            self.assertNotIn("查一下", str(answer))
            joined = "\n".join(str(m.get("content")) for m in seen["msgs"]
                               if isinstance(m, dict))
            self.assertIn("关于你自己", joined)
            self.assertNotIn("这个我查一下", joined)
            # 同一批生活事件不该在提示里出现两遍（流水块被自我查询块替掉）。
            # 注意断言的是块标题「【你这一天」——规则正文里也会提到这个名字。
            self.assertNotIn("【你这一天", joined)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    async def test_plain_greeting_does_not_inject(self):
        root = tempfile.mkdtemp(prefix="selfq_e2e2_")
        saved = {k: os.environ.get(k) for k in
                 ("DATA_DIR", "PERSONA_DATA_DIR", "QQ_DRY_RUN")}
        os.environ["DATA_DIR"] = os.path.join(root, "data")
        os.environ["PERSONA_DATA_DIR"] = os.path.join(root, "data", "persona")
        os.environ["QQ_DRY_RUN"] = "1"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)
        try:
            import qq_openclaw_bridge as bridge
            seen = {}

            async def fake_call(msgs, **kw):
                seen["msgs"] = msgs
                return "在的呀。"

            original = bridge.call_openclaw
            bridge.call_openclaw = fake_call
            try:
                await bridge.ask_openclaw("private:selfq2", "晚上好呀",
                                          speaker_id="1000000001", speaker_nick="铃兰")
            finally:
                bridge.call_openclaw = original
            joined = "\n".join(str(m.get("content")) for m in seen["msgs"]
                               if isinstance(m, dict))
            self.assertNotIn("关于你自己", joined, "普通寒暄不该带自我查询块")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
