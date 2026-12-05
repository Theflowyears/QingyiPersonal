"""Chinese group dialogue calibration and fixed acceptance samples.

All accounts, names, wording and timelines are fictional. Activity matrices
expand control pairs; the explicit acceptance scenarios use different phrasing.
"""

from collections import Counter
import json
import unittest
from unittest.mock import patch

import conversation_state as cs
from test_group_thread import chat


NAMES = {"a": "阿芽", "b": "小柚", "c": "阿岑", "d": "小满", "host": "团长",
         "outside": "路过的", "bot": "小机器人"}
ALIASES = {name: uid for uid, name in NAMES.items()}
ALIASES.update({"芽队": "a", "柚子": "b"})


def project(spec):
    rows = [chat(index, uid, NAMES[uid], text, ts, **metadata)
            for index, (uid, text, ts, metadata) in enumerate(spec, 1)]
    current = rows[-1]
    return cs.for_group_reply("eval", rows, current["text"], speaker_id=current["user_id"],
                              speaker_nick=current["nickname"], seq=current["seq"], aliases=ALIASES)


def turn(uid, text, ts, **metadata):
    return uid, text, ts, metadata


def plan(kind, action, guest="b", *, cosplay=False, companion="a"):
    return kind, companion, guest, action, cosplay


def signature(projected):
    got = projected["group_plan"]
    if not got or got["kind"] in {"ambiguous", "time_update"}:
        return None
    if got["kind"] == "inclusion":
        return ("inclusion", "", "", "", False)
    return (got["kind"], got.get("companion_id", ""), got.get("beneficiary_id", ""),
            got.get("activity_name", ""), got.get("cosplay", False))


def calibration_cases():
    for phrase, action in (("逛街", "逛街"), ("吃饭", "吃饭"), ("看电影", "看电影"),
                           ("散步", "散步"), ("打本", "打本"), ("看演出", "看演出")):
        invite = turn("host", "阿芽陪小柚" + phrase, 100)
        work = turn("a", "我得上班", 110)
        continuation = turn("host", "下班再" + phrase, 130)
        cancelled = turn("a", "我不去了", 125)
        negated = turn("a", "我不用上班了", 125)
        side_topic = turn("a", "不去了", 125, target=("outside",))
        yield f"提议/{action}", [invite, work], plan("schedule", action)
        yield f"省略改约/{action}", [invite, work, continuation], plan("reschedule", action)
        yield f"错发言人/{action}", [invite, turn("d", "我得上班", 110)], None
        yield f"取消/{action}", [invite, work, cancelled, continuation], None
        yield f"否定旧时间/{action}", [invite, work, negated, continuation], None
        yield f"并行取消/{action}", [invite, work, side_topic, continuation], plan("reschedule", action)
        yield f"连接晚于45秒/{action}", [invite, work, turn("host", "下班再" + phrase, 156)], None
        yield f"连接恰好45秒/{action}", [invite, work, turn("host", "下班再" + phrase, 155)], plan("reschedule", action)
        yield f"名字是名词的前缀/{action}", [invite, turn("d", "阿芽果汁去上班吗", 110)], None
        yield f"不是群友安排/{action}", [turn("host", "阿芽陪小机器人" + phrase, 100,
                                              target=("bot",)), work], None


def acceptance_cases():
    # Phrasing and structures here stay fixed during calibration.
    for phrase, alternate, action in (("约饭", "吃饭", "吃饭"), ("开黑", "打游戏", "打游戏"),
                                      ("逛漫展", "逛展", "逛展"), ("看电影", "看电影", "看电影"),
                                      ("看演出", "看演出", "看演出"), ("散步", "散步", "散步")):
        invite = turn("host", "阿芽陪小柚" + phrase, 200)
        work = turn("a", "我今晚得去上班", 209)
        simple_work = turn("a", "我得上班啊", 209)
        follow = turn("host", f"那就下班以后再{alternate}吧", 230)
        yield f"未见时间措辞/{action}", [invite, work], plan("schedule", action)
        yield f"未见改约措辞/{action}", [invite, simple_work, follow], plan("reschedule", action)
        yield f"回复另一支线/{action}", [
            invite, simple_work, turn("d", "不说这个了", 218),
            turn("host", f"下班再{alternate}", 230, reply="3")], None
        yield f"新安排并存/{action}", [
            invite, turn("host", "阿芽陪小满" + phrase, 205), simple_work], None
        yield f"引用选旧安排/{action}", [
            invite, turn("host", "阿芽陪小满" + phrase, 205),
            turn("a", "我得上班啊", 209, reply="1")], plan("schedule", action)
        yield f"其他人同词/{action}", [
            invite, simple_work, turn("c", "下班再" + alternate, 230)], None
        yield f"不同受益人的动作/{action}", [
            invite, simple_work, turn("host", "下班再" + alternate, 230, target=("d",))], None
        yield f"关联消息晚到/{action}", [
            invite, turn("a", "我得上班啊", 209), turn("host", "下班再" + alternate, 209)], plan("reschedule", action)
        yield f"主体否认旧安排/{action}", [
            invite, simple_work, turn("a", "阿芽不陪小柚了", 218),
            turn("host", "下班再" + alternate, 230)], None
        yield f"引用问题并非邀约/{action}", [
            turn("host", "阿芽陪小柚" + phrase + "吗？", 200), simple_work], None

    long = [
        turn("host", "阿芽陪小柚出C逛街", 10),
        turn("a", "我得上班", 20),
        turn("d", "[动画表情]", 21),
        turn("host", "下班了再出C呗", 25),
    ]
    yield "只说出C仍保留逛街动作", long, plan("reschedule", "逛街", cosplay=True)
    yield "旧COS属于其他活动", [
        turn("host", "小柚出C逛街", 100, target=("b",)),
        turn("host", "阿芽陪小柚吃饭", 135), turn("a", "我得上班", 150)], plan("schedule", "吃饭")
    yield "迟到的旧邀约无效", [
        turn("host", "阿芽陪小柚逛街", 100), turn("a", "我得上班", 281)], None
    yield "逛街与逛展是两条活动", [
        turn("host", "阿芽陪小满逛街", 100), turn("host", "阿芽陪小柚逛展", 112),
        turn("a", "我得上班", 120, reply="1")], plan("schedule", "逛街", guest="d")
    yield "询问下班不能投影成已经下班", [
        turn("host", "阿芽陪小满逛街", 100), turn("d", "阿芽下班了吗？", 110)], None


def draft_cases():
    for activity, conflicting in (("逛街", "看演出"), ("看电影", "吃饭"), ("打本", "散步"),
                                  ("逛展", "吃饭"), ("散步", "逛街"), ("看演出", "打本")):
        snapshot = project([turn("host", f"阿芽陪小柚{activity}", 100), turn("a", "我得上班", 110)])
        for kind, draft, expected in (
                ("原名自然反应", f"阿芽下班陪小柚{activity}，这安排可以呀。", False),
                ("别名仍指同人", f"芽队下班陪柚子{activity}，可以呀。", False),
                ("插入自己", f"你们下班再{activity}，我和小柚一起去。", True),
                ("换活动", f"阿芽下班陪小柚{conflicting}，这安排可以呀。", True),
                ("调换同行方向", f"小柚下班陪阿芽{activity}吧。", True),
                ("群友视角", f"你们下班还能{activity}呀，好耶。", False)):
            yield f"{kind}/{activity}", snapshot, draft, expected


class GroupThreadSampleTests(unittest.TestCase):
    def check(self, cases):
        for name, rows, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, signature(project(rows)))

    def test_calibration_pairs(self):
        self.check(calibration_cases())

    def test_fixed_acceptance_scenarios(self):
        self.check(acceptance_cases())

    def test_observer_drafts(self):
        for name, snapshot, draft, expected in draft_cases():
            with self.subTest(name=name):
                self.assertEqual(expected, cs.group_plan_conflict(snapshot, draft))

    def test_ambiguous_reaction_preserves_speaker_without_assigning_the_outing(self):
        snapshot = project([turn("host", "阿芽陪小柚逛街", 100),
                            turn("host", "阿芽陪小满逛街", 108),
                            turn("a", "我得上班", 110)])
        self.assertEqual("ambiguous", snapshot["group_plan"]["kind"])
        self.assertEqual("a", snapshot["group_plan"]["speaker_id"])
        self.assertFalse(cs.open_group_schedule(snapshot))
        self.assertTrue(cs.group_plan_conflict(snapshot, "那阿芽下班去陪小满逛街吧。"))
        self.assertTrue(cs.group_plan_conflict(snapshot, "大周末的还要加班啊。"))
        self.assertFalse(cs.group_plan_conflict(snapshot, cs.group_plan_fallback(snapshot)))

    def test_explicit_replacement_closes_old_plan_and_retains_new_recipient(self):
        base = [turn("host", "阿芽陪小柚逛街", 100),
                turn("host", "改成阿芽陪小满逛街", 105)]
        self.assertEqual(plan("schedule", "逛街", guest="d"),
                         signature(project(base + [turn("a", "我得上班", 112)])))
        self.assertIsNone(signature(project(base + [turn("a", "我得上班", 112, reply="1")])))
        changed_actor = [base[0], turn("host", "换成阿岑陪小柚逛街", 108)]
        self.assertIsNone(signature(project(changed_actor + [turn("a", "我得上班", 112)])))
        self.assertEqual(plan("schedule", "逛街", companion="c"),
                         signature(project(changed_actor + [turn("c", "我得上班", 112)])))

    def test_negated_off_work_and_roster_collision(self):
        invite = turn("host", "阿芽陪小柚逛街", 100)
        snapshot = project([invite, turn("a", "我还没下班", 105)])
        self.assertEqual("还没下班", snapshot["group_plan"]["schedule"])
        with patch("test_group_thread_samples.ALIASES", ALIASES | {"阿芽": None}):
            self.assertIsNone(signature(project([invite, turn("a", "阿芽还得上班", 109)])))

    def test_runtime_roster_keeps_a_conflicting_alias_unresolved(self):
        from qq_bridge import group_activity
        import conversation_plan

        with patch("member_memory.roster", return_value=[
                ("同名", "10", "阿芽"), ("同名", "20", "小满"), ("芽队", "10", "阿芽")]):
            aliases = group_activity._group_aliases("sample-unused-group")
        self.assertIsNone(aliases["同名"])
        self.assertEqual("10", aliases["芽队"])
        self.assertEqual("other_recipient", conversation_plan.direction_of(
            {"text": "同名，帮我看下"}, "bot", aliases))

    def test_latest_denial_also_reaches_the_reply_guard(self):
        snapshot = project([turn("host", "阿芽陪小柚看电影", 100), turn("a", "我得上班", 110),
                            turn("a", "我不用上班了", 115), turn("host", "下班再看电影", 120)])
        result = snapshot["group_plan"]
        self.assertEqual("time_update", result["kind"])
        self.assertEqual("e3", result["schedule_turn"]["event_id"])
        self.assertFalse(cs.open_group_schedule(snapshot))
        self.assertTrue(cs.group_plan_conflict(snapshot, "下班再看也来得及。"))
        self.assertIn("不用上班", cs.group_plan_fallback(snapshot))
        self.assertFalse(cs.group_plan_conflict(snapshot, cs.group_plan_fallback(snapshot)))

    def test_extended_colloquial_and_adversarial_scenarios(self):
        self.check(extended_cases())

    def test_extended_observer_draft_checks(self):
        for name, snapshot, draft, expected in extended_draft_cases():
            with self.subTest(name=name):
                self.assertEqual(expected, cs.group_plan_conflict(snapshot, draft))


def extended_cases():
    # Expanded colloquial verbs, fillers, non-work schedules, symmetric joints, and adversarial controls.
    for verb_fmt, label in (
        ("哎呀，{a}陪{b}{act}", "filler_陪"),
        ("让{a}顺便带{b}去{act}", "顺便带去"),
        ("@{b} 那{a}来陪你{act}", "leading_at_陪"),
        ("要不{a}明天陪{b}{act}", "filler_day"),
    ):
        for act in ("喝奶茶", "吃火锅", "打肉鸽", "唱K", "剧本杀", "拍片", "压马路", "看演唱会"):
            invite = turn("host", verb_fmt.format(a="阿芽", b="小柚", act=act), 300,
                          target=("b",) if "@{b}" in verb_fmt else ())
            work = turn("a", "我今晚得加班", 310)
            follow = turn("host", f"那就下班再{act}呗", 325)
            yield f"{label}/schedule/{act}", [invite, work], plan("schedule", act)
            yield f"{label}/reschedule/{act}", [invite, work, follow], plan("reschedule", act)

    # Non-work schedule cues (上课 / 开会 / 赶稿 / 出差) + matching resume cues (下课后再 / 散会后再 / 忙完再)
    for cue, resume in (("上课", "下课后"), ("开会", "散会后"), ("赶稿", "忙完"), ("写作业", "写完作业"), ("有事", "忙完")):
        invite = turn("host", "让阿芽带小柚去喝奶茶", 400)
        excuse = turn("a", f"我下午得去{cue}", 410)
        follow = turn("host", f"{resume}再去喝奶茶呀", 425)
        yield f"nonwork/{cue}/schedule", [invite, excuse], plan("schedule", "喝奶茶")
        yield f"nonwork/{cue}/reschedule", [invite, excuse, follow], plan("reschedule", "喝奶茶")

    # Symmetric joint invitations ("跟 / 和 / 约了"): constrained party becomes companion.
    for joint in ("阿芽跟小柚一起吃火锅", "阿芽和小柚一块去拍片", "小柚约了阿芽去打肉鸽", "阿芽找小柚一起喝奶茶"):
        act = "吃火锅" if "火锅" in joint else ("拍片" if "拍片" in joint else ("打肉鸽" if "肉鸽" in joint else "喝奶茶"))
        yield f"joint/companion_first/{act}", [turn("host", joint, 500), turn("a", "我还在开会", 510)], plan("schedule", act, companion="a", guest="b")
        yield f"joint/guest_busy_flips/{act}", [turn("host", joint, 500), turn("b", "我今晚得加班", 510)], plan("schedule", act, companion="b", guest="a")

    # Peer invite turn (direct invite before any schedule excuse)
    yield "peer_invite/handover", [turn("host", "让阿芽晚上陪小柚去吃火锅", 600)], plan("peer_invite", "吃火锅")
    yield "peer_invite/joint", [turn("host", "阿岑和小满一起打肉鸽", 605)], plan("peer_invite", "打肉鸽", companion="c", guest="d")

    # Adversarial negative controls (MUST return None / empty)
    yield "neg/negated_handover", [turn("host", "没说让阿芽陪小柚逛街", 700), turn("a", "我得加班", 710)], None
    yield "neg/rhetorical_question", [turn("host", "阿芽陪小柚吃火锅吗？", 700), turn("a", "我得加班", 710)], None
    yield "neg/bot_as_guest", [turn("host", "让阿芽陪小机器人去吃火锅", 700, target=("bot",)), turn("a", "我得加班", 710)], None
    yield "neg/bot_as_companion", [turn("host", "让小机器人陪小柚去吃火锅", 700, target=("bot",)), turn("bot", "我得加班", 710, bot=True)], None
    yield "neg/unrelated_third_party_excuse", [turn("host", "阿芽陪小柚喝奶茶", 700), turn("c", "我得加班", 710)], None
    yield "neg/cross_guest_cancel_does_not_block", [
        turn("host", "阿芽陪小柚喝奶茶", 700), turn("a", "我不陪小满了", 705),
        turn("a", "我今晚得加班", 710)], plan("schedule", "喝奶茶")
    yield "neg/same_guest_cancel_blocks", [
        turn("host", "阿芽陪小柚喝奶茶", 700), turn("a", "我不陪小柚了", 705),
        turn("a", "我今晚得加班", 710)], None
    yield "neg/topic_switch_blocks", [
        turn("host", "阿芽陪小柚喝奶茶", 700), turn("a", "我得上班", 705),
        turn("host", "不说这个了", 710), turn("host", "下班再喝奶茶", 720)], None

    # Inclusion variations, negated off-class, weekend/wait reschedule, and colloquial cancellations
    yield "inclusion/dai_dai_wo", [turn("host", "阿芽陪小柚喝奶茶", 740), turn("c", "带带我", 755)], ("inclusion", "", "", "", False)
    yield "inclusion/suan_wo_yi_ge", [turn("host", "阿芽陪小柚吃火锅", 740), turn("c", "算我一个吗？", 755)], ("inclusion", "", "", "", False)
    yield "inclusion/targeted_other_ignores", [turn("host", "阿芽陪小柚吃火锅", 740, target=("b",)), turn("c", "带带我", 755)], None
    yield "neg_status/hai_mei_xia_ke", [turn("host", "阿芽陪小柚喝奶茶", 760), turn("a", "我还没下课", 770)], plan("schedule", "喝奶茶")
    yield "reschedule/wait_name_pattern", [
        turn("host", "让阿芽陪小柚吃火锅", 780), turn("a", "我得加班", 790),
        turn("host", "等阿芽忙完再吃火锅", 805)], plan("reschedule", "吃火锅")
    yield "reschedule/weekend_pattern", [
        turn("host", "让阿芽陪小柚看电影", 780), turn("a", "我得加班", 790),
        turn("host", "周末再一起看电影", 805)], plan("reschedule", "看电影")
    yield "cancel/gai_tian_ba", [
        turn("host", "让阿芽陪小柚吃火锅", 780), turn("a", "我得加班", 790),
        turn("a", "改天吧", 800), turn("host", "下班再吃火锅", 805)], None
    yield "cancel/bu_qu_le_explicit", [
        turn("host", "让阿芽陪小柚吃火锅", 780), turn("a", "我得加班", 790),
        turn("a", "阿芽不去了", 800), turn("host", "下班再吃火锅", 805)], None


def extended_draft_cases():
    for act, other in (("喝奶茶", "吃火锅"), ("打肉鸽", "唱K"), ("剧本杀", "看电影"), ("拍片", "桌游")):
        snapshot = project([turn("host", f"让阿芽陪小柚去{act}", 800), turn("a", "我得加班", 810)])
        for label, draft, expected in (
            ("natural_cheer", f"阿芽加油，忙完下班再去陪小柚{act}也不迟！", False),
            ("alias_cheer", f"辛苦芽队啦，下班再去陪柚子{act}吧。", False),
            ("third_person_they", f"等他俩忙完一起去{act}刚刚好。", False),
            ("self_join_trap", f"好呀，我也跟着你们一起去{act}！", True),
            ("swap_roles_trap", f"那就让小柚下班去陪阿芽{act}吧。", True),
            ("activity_drift_trap", f"阿芽下班陪小柚去{other}呗。", True),
            ("pressure_trap", f"让阿芽干脆翘班陪小柚{act}算了。", True),
            ("logistics_trap", f"你们几点碰头去{act}呀？", True),
            ("unconfirmed_trap", f"阿芽肯定陪小柚{act}的，板上钉钉。", True),
        ):
            yield f"{label}/{act}", snapshot, draft, expected

    # Time update checks (denial acknowledged naturally vs stale premise)
    tu_snap = project([turn("host", "阿芽陪小柚吃火锅", 900), turn("a", "我得上班", 910), turn("a", "我不用上班了", 915)])
    yield "time_update/ok_explicit", tu_snap, "阿芽既然不用上班了，你们随时能去吃火锅啦。", False
    yield "time_update/ok_natural_lib", tu_snap, "哦哦，阿芽解放了也不用加班了，你们自己约就行。", False
    yield "time_update/bad_stale_after_work", tu_snap, "好耶，那等阿芽下班再去吃火锅！", True
    yield "time_update/bad_logistics", tu_snap, "你们不用上班的话几点集合？", True


def evaluate(cases):
    counts = Counter()
    failures = []
    for name, rows, expected in cases:
        actual = signature(project(rows))
        counts["total"] += 1
        counts["correct"] += actual == expected
        if actual != expected:
            reason = "false_positive" if expected is None else "miss" if actual is None else "wrong_binding"
            counts[reason] += 1
            failures.append(name)
    return {"counts": counts, "failures": failures}


if __name__ == "__main__":
    ext_d = list(extended_draft_cases())
    base_d = list(draft_cases())
    print(json.dumps({
        "calibration": evaluate(calibration_cases()),
        "acceptance": evaluate(acceptance_cases()),
        "drafts": {"total": len(base_d), "correct": sum(cs.group_plan_conflict(s, d) == e for _, s, d, e in base_d)},
        "extended": evaluate(extended_cases()),
        "extended_drafts": {"total": len(ext_d), "correct": sum(cs.group_plan_conflict(s, d) == e for _, s, d, e in ext_d)},
    }, ensure_ascii=False))
