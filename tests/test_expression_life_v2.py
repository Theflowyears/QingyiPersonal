"""回归锁：表达层 v2 + 机房生活线。

对应《清漪_迭代实施方案 v1.0》附录A「实施者最小测试任务包」，只挑能用纯代码
判定、且对应真实生产样本的那几条：

    监控梗主客倒转     → utterance_binding / response_guards
    酸奶链无据亲历     → source_envelope / response_guards
    哪儿有趣两轮同问   → question_debt / response_guards
    冷场无素材开场     → life_line（生活线提供真实素材）
    她自己的一天       → life_line（动线→事件→经历）
    2.5 秒诚实口径     → deadline_budget

纪律：
  · 全部隔离。DATA_DIR 指向临时目录，跑完即弃，不写真实 data/。
  · 不联网、不调模型。所有判定都是本地纯函数 + 临时 SQLite。
  · 断言判的是**结构与事实约束**，不是「必须说出某句台词」。
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot")
if BOT not in sys.path:
    sys.path.insert(0, BOT)

import deadline_budget
import home_context
import life_line
import question_debt
import response_guards
import source_envelope as se
import turn_view
import utterance_binding as ub

SELF = "BOT"
TZ = ZoneInfo("Asia/Hong_Kong")


class IsolatedData(unittest.TestCase):
    """给需要写账本的用例准备一个临时 DATA_DIR。"""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="qingyi_v2_")
        self._saved = {k: os.environ.get(k) for k in
                       ("DATA_DIR", "PERSONA_DATA_DIR", "LIFE_LINE_ENABLED",
                        "PERSONA_LIFE_FRAME")}
        os.environ["DATA_DIR"] = os.path.join(self.root, "data")
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.root, "data", "persona")
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.root, ignore_errors=True)


# ══════════════════════════════════════════════════════════════
# 1. 归属绑定：监控梗不能倒转
# ══════════════════════════════════════════════════════════════
class AttributionBinding(unittest.TestCase):
    MONITOR = [
        {"event_id": "e1", "speaker_id": "U", "text": "小深你怎么知道我在忙", "at": 100},
        {"event_id": "e2", "speaker_id": SELF, "text": "本鱼在你身上装了监控啊。", "at": 102},
        {"event_id": "e3", "speaker_id": SELF, "text": "真要是忙疯了就吱一声，又不咬人。", "at": 103},
        {"event_id": "e4", "speaker_id": "U", "text": "又装监控", "at": 114},
    ]

    def test_echo_of_bot_claim_attributes_to_bot(self):
        """用户复述她自己的话 → 命题归属必须是 bot，不能算成用户的主张。"""
        owner = ub.find_proposition_owner("又装监控", self.MONITOR, SELF)
        self.assertEqual("bot", owner["owner"])
        self.assertEqual("e2", owner["event_id"])
        self.assertIn("监控", owner["span"])

    def test_user_own_claim_stays_with_user(self):
        turns = [{"event_id": "b1", "speaker_id": "U", "text": "我今天被领导骂了", "at": 1},
                 {"event_id": "b2", "speaker_id": SELF, "text": "怎么骂的", "at": 2}]
        self.assertEqual("user", ub.find_proposition_owner("我今天被领导骂了", turns, SELF)["owner"])

    def test_reversal_is_blocked(self):
        """"差点就信了"在这轮必须被判为归属倒转。"""
        issue = ub.attribution_issue("又装监控", "哼，差点就信了。", self.MONITOR, SELF)
        self.assertIsNotNone(issue)
        self.assertEqual("attribution_reversed", issue["code"])
        self.assertEqual("e2", issue["source_claim_event_id"])

    def test_quote_span_must_exist_verbatim(self):
        bound = ub.bind(SELF, "刚尝了一口", quote="尝了一口", quote_source="本鱼刚尝了一口")
        self.assertIsNotNone(bound["quote_span"])
        bad = ub.bind(SELF, "刚尝了一口", quote="买了酸奶", quote_source="本鱼刚尝了一口")
        self.assertIsNone(bad["quote_span"])
        self.assertTrue(bad["quote_unverified"])


# ══════════════════════════════════════════════════════════════
# 2. 回合视图：按往返取，不按气泡取
# ══════════════════════════════════════════════════════════════
class TurnViewShape(unittest.TestCase):
    def test_bubbles_merge_into_one_turn(self):
        turns = [{"event_id": "a", "speaker_id": SELF, "text": "在的", "at": 100},
                 {"event_id": "b", "speaker_id": SELF, "text": "怎么了", "at": 102},
                 {"event_id": "c", "speaker_id": "U", "text": "没事", "at": 130}]
        merged = turn_view.merge_bubbles(turns, gap=8.0, self_id=SELF)
        self.assertEqual(2, len(merged))
        self.assertEqual("在的\n怎么了", merged[0]["text"])
        self.assertEqual(["a", "b"], merged[0]["event_ids"])

    def test_unrelated_speaker_breaks_merge(self):
        turns = [{"event_id": "a", "speaker_id": SELF, "text": "一", "at": 100},
                 {"event_id": "b", "speaker_id": "U", "text": "二", "at": 101},
                 {"event_id": "c", "speaker_id": SELF, "text": "三", "at": 102}]
        self.assertEqual(3, len(turn_view.merge_bubbles(turns, self_id=SELF)))

    def test_exchanges_counts_complete_rounds(self):
        turns = [{"event_id": "1", "speaker_id": "U", "text": "问", "at": 1, "role": "user"},
                 {"event_id": "2", "speaker_id": SELF, "text": "答", "at": 2, "role": "assistant"},
                 {"event_id": "3", "speaker_id": "U", "text": "再问", "at": 3, "role": "user"},
                 {"event_id": "4", "speaker_id": SELF, "text": "再答", "at": 4, "role": "assistant"}]
        self.assertEqual(2, len(turn_view.exchanges({"recent_turns": turns})))

    def test_stale_epoch_is_not_current(self):
        self.assertTrue(turn_view.is_current(5, 5))
        self.assertFalse(turn_view.is_current(4, 5))


# ══════════════════════════════════════════════════════════════
# 3. 问题债：同槽位不能连问
# ══════════════════════════════════════════════════════════════
class QuestionDebt(unittest.TestCase):
    def test_slot_object_converges_across_wording(self):
        first = question_debt.extract_question("那你倒是说说，哪儿有趣？")
        second = question_debt.extract_question("到底哪儿有趣？")
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(first["normalized_question"], second["normalized_question"])

    def test_repeat_within_six_replies_is_blocked(self):
        ok, code, _detail = question_debt.may_ask(
            None, "到底哪儿有趣？",
            recent_replies=["哼，本鱼发呆当然有趣。", "那你倒是说说，哪儿有趣？"],
            user_turns_since=9, seconds_since=99999)
        self.assertFalse(ok)
        self.assertEqual("same_slot_recent", code)

    def test_cooldown_blocks_even_for_new_object(self):
        ok, code, _detail = question_debt.may_ask(
            None, "你喜欢什么颜色？", recent_replies=["那你倒是说说，哪儿有趣？"],
            user_turns_since=1, seconds_since=30)
        self.assertFalse(ok)
        self.assertEqual("cooldown", code)

    def test_new_object_after_cooldown_is_allowed(self):
        ok, code, _ = question_debt.may_ask(
            None, "你喜欢什么颜色？", recent_replies=["那你倒是说说，哪儿有趣？"],
            user_turns_since=5, seconds_since=900)
        self.assertTrue(ok)
        self.assertEqual("ok", code)

    def test_exception_requires_reason(self):
        ok, code, _ = question_debt.may_ask(
            None, "到底哪儿有趣？", recent_replies=["那你倒是说说，哪儿有趣？"],
            reason="user_requested")
        self.assertTrue(ok)
        self.assertIn("exception", code)

    def test_affirmation_is_not_an_answer(self):
        self.assertFalse(question_debt.answered_by(None, "这样很有趣"))
        self.assertTrue(question_debt.answered_by(None, "因为你会自己跟自己玩啊"))


# ══════════════════════════════════════════════════════════════
# 4. 来源守卫：查到 ≠ 去过
# ══════════════════════════════════════════════════════════════
class SourceGuard(unittest.TestCase):
    YOGURT = "本鱼刚把袋子从冰箱里拿出来，尝了一口蓝莓味的。"

    def test_retrieved_cannot_justify_experience(self):
        capsule = [se.support("art-1", "retrieved", allows=("external_fact",))]
        result = se.guard(self.YOGURT, capsule)
        self.assertIn(result["verdict"], ("repair", "degrade"))

    def test_explicit_allows_cannot_bypass_deny(self):
        """来源自己声明「允许亲历」也不行 —— 否则这条通道就形同虚设。"""
        capsule = [se.support("art-1", "retrieved",
                              allows=("external_fact", "embodied_experience"))]
        self.assertIn(se.guard(self.YOGURT, capsule)["verdict"], ("repair", "degrade"))

    def test_persona_life_event_unlocks_experience(self):
        """生活线里真的记过这件事，才允许她说。"""
        capsule = [se.support("life-1", "persona_frame",
                              allows=("embodied_experience",),
                              derived_from=("art-1",),
                              text="有人带了酸奶进来，我拆开尝了一口，是蓝莓味的")]
        self.assertEqual("accept", se.guard(self.YOGURT, capsule)["verdict"])

    def test_persona_life_event_does_not_unlock_unrelated_experience(self):
        """有生活事件 ≠ 什么都能说：没记过的事仍然不许当成亲历。"""
        capsule = [se.support("life-2", "persona_frame",
                              allows=("embodied_experience",),
                              text="把今天的监控翻了一遍，曲线平得像什么都没发生")]
        self.assertIn(se.guard(self.YOGURT, capsule)["verdict"], ("repair", "degrade"))

    def test_persona_channel_can_be_switched_off(self):
        capsule = [se.support("life-1", "persona_frame",
                              allows=("embodied_experience",),
                              text="有人带了酸奶进来，我拆开尝了一口")]
        self.assertEqual("repair",
                         se.guard(self.YOGURT, capsule, allow_persona=False)["verdict"])

    def test_negative_and_hypothetical_pass(self):
        self.assertEqual("accept", se.guard("我没吃过那个。", [])["verdict"])
        self.assertEqual("accept", se.guard("要是你吃过会喜欢吗", [])["verdict"])

    def test_talking_about_user_is_not_her_experience(self):
        self.assertEqual("accept", se.guard("你吃了吗？", [])["verdict"])

    def test_strip_uses_offsets_and_keeps_rest(self):
        capsule = [se.support("art-1", "retrieved", allows=("external_fact",))]
        text = "本鱼刚尝了一口。你吃了吗？"
        result = se.guard(text, capsule)
        stripped = se.strip_spans(text, result["repair_spans"])
        self.assertEqual("你吃了吗？", stripped)

    def test_persona_frame_cannot_support_external_fact(self):
        capsule = [se.support("life-1", "persona_frame",
                              allows=("embodied_experience", "external_fact"))]
        self.assertEqual("repair", se.guard("今天香港下雨了。", capsule)["verdict"])


# ══════════════════════════════════════════════════════════════
# 5. 表达守卫：三条样本一次跑通
# ══════════════════════════════════════════════════════════════
class ResponseGuards(unittest.TestCase):
    MONITOR = AttributionBinding.MONITOR

    def test_attribution_is_rewritten_not_repeated(self):
        text, report = response_guards.apply("哼，差点就信了。", user_text="又装监控",
                                             turns=self.MONITOR)
        self.assertNotIn("差点就信", text)
        self.assertIn("attribution_reversed", [i["code"] for i in report["issues"]])

    def test_unsupported_experience_is_stripped(self):
        text, report = response_guards.apply(
            "本鱼刚把袋子从冰箱里拿出来，尝了一口。你吃了吗？",
            user_text="是什么口味的", capsule=[])
        self.assertEqual("你吃了吗？", text)
        self.assertEqual("repair", report["verdict"])

    def test_experience_allowed_with_life_support(self):
        capsule = [se.support("life-9", "persona_frame",
                              allows=("embodied_experience",),
                              text="有人带了酸奶进来，我拆开尝了一口")]
        text, report = response_guards.apply(
            "本鱼刚把袋子从冰箱里拿出来，尝了一口。", user_text="在吗", capsule=capsule)
        self.assertIn("尝了一口", text)
        self.assertEqual("accept", report["verdict"])

    def test_experience_blocked_when_life_does_not_cover_it(self):
        capsule = [se.support("life-10", "persona_frame",
                              allows=("embodied_experience",),
                              text="把今天的监控翻了一遍，曲线平得像什么都没发生")]
        text, report = response_guards.apply(
            "本鱼刚把袋子从冰箱里拿出来，尝了一口。你吃了吗？",
            user_text="在吗", capsule=capsule)
        self.assertNotIn("尝了一口", text)
        self.assertEqual("repair", report["verdict"])

    def test_repeated_question_is_dropped_when_other_content_exists(self):
        text, report = response_guards.apply(
            "哼，本鱼发呆确实有点东西。那你倒是说说，到底哪儿有趣？",
            user_text="这样很有趣",
            recent_replies=["那你倒是说说，哪儿有趣？"])
        self.assertNotIn("哪儿有趣", text)
        self.assertIn("有点东西", text)
        self.assertEqual("repair", report["verdict"])

    def test_never_returns_empty(self):
        text, _report = response_guards.apply("", user_text="在吗")
        self.assertEqual("", text)          # 空输入原样返回，由上层判沉默


# ══════════════════════════════════════════════════════════════
# 6. 机房生活线
# ══════════════════════════════════════════════════════════════
class HomeContext(unittest.TestCase):
    """人设 2026-11-17 纠偏后：她住香港，是个有烟火气的真人。

    旧版把「下楼、便利店、街市」列进禁区，等于要求她一天只活在机柜之间——
    用户明确否掉了。现在禁区收窄为「对外部世界的具体断言」。
    """

    def test_daily_life_is_allowed(self):
        for text in ("我刚下楼买了瓶水", "楼下便利店换了新口味",
                     "去街市买了点菜", "在茶餐厅坐了半个钟"):
            self.assertEqual([], home_context.out_of_bounds(text), "误拦日常：" + text)

    def test_unverifiable_claims_are_detected(self):
        self.assertTrue(home_context.out_of_bounds("我住在 3 号铺楼上"))
        self.assertTrue(home_context.out_of_bounds("新闻说今晚要停水"))
        self.assertTrue(home_context.out_of_bounds("我同事今天请假了"))

    def test_home_is_neighbourhood_level_only(self):
        self.assertEqual("neighbourhood", home_context.HOME["precision"])
        self.assertIsNone(home_context.HOME["street"])
        self.assertIsNone(home_context.HOME["district"])
        self.assertIn("香港", home_context.describe())


class LifeLine(IsolatedData):
    def test_only_elapsed_beats_are_materialized(self):
        """不能写「今晚打算做什么」：未来时段不生成经历。"""
        now = datetime(2026, 11, 17, 9, 0, tzinfo=TZ)
        lives = life_line.generate_day(now=now)
        beats = {life["beat"] for life in lives}
        self.assertIn("dawn", beats)
        self.assertIn("morning", beats)
        self.assertNotIn("night", beats)
        for life in lives:
            self.assertLessEqual(life["at"], now.timestamp())

    def test_record_writes_event_and_non_legacy_episode(self):
        now = datetime(2026, 11, 17, 21, 30, tzinfo=TZ)
        lives = life_line.generate_day(now=now)
        written = life_line.record(lives)
        self.assertGreater(len(written), 0)
        import sqlite3
        db = os.path.join(os.environ["PERSONA_DATA_DIR"], "cognition.db")
        con = sqlite3.connect(db)
        try:
            events = con.execute(
                "SELECT COUNT(*) FROM event WHERE kind='life_event'").fetchone()[0]
            episodes = con.execute(
                "SELECT COUNT(*) FROM episode WHERE is_legacy=0").fetchone()[0]
            sources = {row[0] for row in con.execute(
                "SELECT DISTINCT source FROM event WHERE kind='life_event'")}
        finally:
            con.close()
        self.assertEqual(len(written), events)
        self.assertEqual(len(written), episodes)
        self.assertEqual({"persona_frame"}, sources)

    def test_record_is_idempotent(self):
        now = datetime(2026, 11, 17, 21, 30, tzinfo=TZ)
        lives = life_line.generate_day(now=now)
        first = life_line.record(lives)
        second = life_line.record(lives)
        self.assertGreater(len(first), 0)
        self.assertEqual([], second)

    def test_out_of_bounds_life_is_dropped(self):
        bad = {"beat": "test", "at": time.time(), "kind": "routine",
               "text": "新闻说楼下那家 3 号铺要关门了", "place": "楼下"}
        self.assertEqual([], life_line.record([bad]))

    def test_daily_life_is_recorded(self):
        ok = {"beat": "test2", "at": time.time(), "kind": "routine",
              "text": "下楼买了瓶水", "place": "楼下"}
        self.assertEqual(1, len(life_line.record([ok])))

    def test_reading_is_traceable_to_source(self):
        now = datetime(2026, 11, 17, 23, 0, tzinfo=TZ)
        sources = [{"ref": "evt_art1", "topic": "香港今晚降温"}]
        lives = life_line.generate_day(now=now, sources=sources)
        readings = [life for life in lives if life["kind"] == "reading"]
        self.assertTrue(readings)
        self.assertEqual(["evt_art1"], readings[0]["derived_from"])
        self.assertIn("降温", readings[0]["text"])

    def test_hash_like_topics_are_rejected(self):
        """天气工具存的是城市名 sha，不能拿来当话题。

        线上实测过：她的记忆里出现「读到一条讲 d47197e042d567 的」。
        宁可不写这一条，也不能把哈希塞进她的经历。
        """
        # 线上实测踩过两种：天气的 sha，以及 B 站 BV 号
        self.assertFalse(life_line.readable_topic("d47197e042d567"))
        self.assertFalse(life_line.readable_topic("BV1KgsP6JEKn"))
        self.assertFalse(life_line.readable_topic("evt_3f48c10182eae6"))
        self.assertFalse(life_line.readable_topic("abc123def456ghi789jkl000"))
        self.assertTrue(life_line.readable_topic("香港今晚降温"))
        self.assertTrue(life_line.readable_topic("明日方舟 新活动"))
        self.assertTrue(life_line.readable_topic("A new coffee shop in Hong Kong"))

    def test_sources_skip_hash_refs(self):
        import self_model
        self_model.record_tool_result("weather", "d47197e042d567", ok=True,
                                      session="private:1")
        self.assertEqual([], life_line.sources_from_recent_tools())

    def test_sources_accept_readable_refs(self):
        import self_model
        self_model.record_tool_result("curiosity_search", "香港今晚降温", ok=True,
                                      session="curiosity")
        topics = [x["topic"] for x in life_line.sources_from_recent_tools()]
        self.assertIn("香港今晚降温", topics)

    def test_render_block_is_empty_without_history(self):
        self.assertEqual("", life_line.render_block())

    def _record_recent_routine(self):
        self.assertEqual(1, len(life_line.record([{
            "beat": "fixture", "at": time.time(), "kind": "routine",
            "text": "下楼买了瓶水", "place": "楼下",
        }])))

    def test_render_block_after_record(self):
        self._record_recent_routine()
        block = life_line.render_block(limit=3)
        self.assertIn("你这一天", block)
        self.assertIn("香港", home_context.describe())

    def test_supports_allow_experience(self):
        self._record_recent_routine()
        capsule = life_line.supports(limit=3)
        self.assertTrue(capsule)
        for item in capsule:
            self.assertEqual("persona_frame", item["origin_kind"])
            self.assertIn("embodied_experience", item["allows"])

    def test_disabled_switch_stops_writing(self):
        os.environ["LIFE_LINE_ENABLED"] = "0"
        self.assertFalse(home_context.enabled())
        self.assertEqual([], life_line.tick(now=datetime.now(TZ)))


# ══════════════════════════════════════════════════════════════
# 7. 2.5 秒诚实口径
# ══════════════════════════════════════════════════════════════
class LifeBackfill(IsolatedData):
    """历史回填：只补站得住的两样，且可反复跑。"""

    def _seed(self, day, count):
        import datetime
        import self_model
        tz = ZoneInfo("Asia/Hong_Kong")
        base = datetime.datetime(2026, 11, day, 12, 0, tzinfo=tz).timestamp()
        for i in range(count):
            self_model.record_event(
                "group_message", ts=base + i * 60, session="group:1",
                actor_qq="2", visibility="group", payload={"text": "x%d" % i},
                dedupe="seed:%d:%d" % (day, i))

    def test_backfill_writes_routine_and_interaction_only(self):
        import datetime
        self._seed(10, 7)
        rows = life_line.backfill(datetime.date(2026, 11, 10), datetime.date(2026, 11, 11))
        self.assertEqual(2, len(rows))
        texts = [t for _c, t in life_line.day_digest(datetime.date(2026, 11, 10))]
        # 互动量只说热闹程度，不报条数：「说了 232 次话」这种不是人话
        self.assertIn(life_line._interaction_text(7), texts)
        # 没有当时的来源，就不许出现「读到某条资讯」这类具体见闻
        self.assertFalse(any(t.startswith("读到一条讲") for t in texts), texts)

    def test_backfill_marks_every_row(self):
        import datetime
        import os
        import sqlite3
        self._seed(11, 3)
        life_line.backfill(datetime.date(2026, 11, 11), datetime.date(2026, 11, 11))
        db = os.path.join(os.environ["PERSONA_DATA_DIR"], "cognition.db")
        conn = sqlite3.connect(db)
        total = conn.execute("select count(*) from event where kind='life_event'").fetchone()[0]
        marked = conn.execute("select count(*) from event where kind='life_event' "
                              "and payload like '%\"backfilled\": true%'").fetchone()[0]
        conn.close()
        self.assertGreater(total, 0)
        self.assertEqual(total, marked, "回填的记录必须全部带 backfilled 标记")

    def test_interaction_text_never_prints_numbers(self):
        for n in (1, 9, 10, 59, 60, 199, 200, 499, 500, 5000):
            text = life_line._interaction_text(n)
            self.assertTrue(text)
            self.assertFalse(any(ch.isdigit() for ch in text), "报数字了：" + text)

    def test_heard_beat_is_traceable(self):
        """群里听到的日常必须挂得住来源：她确实看到了那句，才能记成「听人说起」。"""
        import datetime
        import self_model
        tz = ZoneInfo("Asia/Hong_Kong")
        base = datetime.datetime(2026, 11, 13, 12, 0, tzinfo=tz).timestamp()
        eid = self_model.record_event(
            "group_message", ts=base, session="group:1", actor_qq="2",
            visibility="group", payload={"text": "今天加班到九点"}, dedupe="heard-1")
        lives = life_line.generate_day(day=datetime.date(2026, 11, 13), interactions=1)
        heard = [life for life in lives if life["kind"] == "heard"]
        self.assertTrue(heard, "有群众素材却没生成 heard")
        self.assertEqual([eid], heard[0]["derived_from"])
        self.assertIn("群里", heard[0]["text"])

    def test_backfill_is_idempotent(self):
        import datetime
        self._seed(12, 2)
        first = life_line.backfill(datetime.date(2026, 11, 12), datetime.date(2026, 11, 12))
        second = life_line.backfill(datetime.date(2026, 11, 12), datetime.date(2026, 11, 12))
        self.assertGreater(first[0]["written"], 0)
        self.assertEqual(0, second[0]["written"], "重复跑不该再写一遍")


class DeadlineBudget(unittest.TestCase):
    def test_remaining_counts_from_ingress(self):
        start = time.monotonic() - 1.0
        budget = deadline_budget.DeadlineBudget(start, first_limit=2.5)
        self.assertAlmostEqual(1.5, budget.remaining(), places=1)
        self.assertAlmostEqual(1.1, budget.remaining_for_generation(), places=1)

    def test_expired_when_over_limit(self):
        budget = deadline_budget.DeadlineBudget(time.monotonic() - 3.0, first_limit=2.5)
        self.assertTrue(budget.expired())
        self.assertEqual(0.0, budget.remaining_for_generation())

    def test_verdict_requires_substantive_and_accepted(self):
        budget = deadline_budget.DeadlineBudget(time.monotonic(), first_limit=2.5)
        self.assertEqual("unmeasured", budget.honest_verdict())
        budget = deadline_budget.DeadlineBudget(time.monotonic() - 0.5)
        budget.mark("first_submit")
        budget.mark("first_substantive")
        budget.mark("first_accepted")
        self.assertEqual("pass", budget.honest_verdict())

    def test_unknown_is_not_pass(self):
        budget = deadline_budget.DeadlineBudget(time.monotonic() - 0.5)
        budget.mark("first_substantive")
        budget.mark("first_unknown")
        self.assertEqual("unknown", budget.honest_verdict())

    def test_merge_keeps_earliest_ingress(self):
        self.assertEqual(1.0, deadline_budget.merge_ingress([3.0, 1.0, 2.0]))


class HomeAmbientLifeTests(IsolatedData):
    def test_ambient_weather_and_local_use_observed_source_and_gate(self):
        from datetime import datetime as _dt
        today = life_line._day_key(_dt.now(life_line._tz()))
        now_ts = time.time()
        life_line.save_ambient({
            "day": today,
            "city": "香港",
            "weather": {
                "city": "香港",
                "now_temp": 22,
                "humidity": 72,
                "forecast": "初时大致多云",
                "warnings": [],
                "summary": "香港现在约 22°C，湿度约 72%，初时大致多云",
            },
            "weather_ts": now_ts,
            "local_events": ["港岛傍晚微风干燥"],
            "local_ts": now_ts,
        })
        self.assertIsNotNone(life_line.get_ambient_weather())
        self.assertEqual(life_line.get_ambient_local(), ["港岛傍晚微风干燥"])
        self.assertTrue(life_line.asks_about_home_ambient("你家附近今天有什么事吗"))
        self.assertTrue(life_line.asks_about_home_ambient("吃啦，今天你那天气怎么样"))
        self.assertFalse(life_line.asks_about_home_ambient("帮我搜一下明日方舟攻略"))

        life_line.record([{
            "beat": "ambient_weather",
            "at": now_ts,
            "kind": "ambient_weather",
            "source": "observed",
            "text": "香港现在约 22°C，湿度约 72%",
            "place": "香港",
            "derived_from": [],
        }])
        caps = life_line.supports(limit=5, days=1)
        obs = [c for c in caps if c["origin_kind"] == "observed"]
        self.assertTrue(obs)
        self.assertIn("external_fact", obs[0]["allows"])
        # Normal persona_frame beats still cannot authorize external_fact
        res = se.guard("今天香港下雨了。", [se.support("life-x", "persona_frame", allows=("embodied_experience",))])
        self.assertEqual(res["verdict"], "repair")


if __name__ == "__main__":
    unittest.main()
