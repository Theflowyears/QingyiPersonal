"""Evidence-bound roles and observer voice for overlapping group conversations."""

from copy import deepcopy
import unittest

import conversation_state as state


def chat(seq, uid, name, text, at, *, target=(), reply=None, bot=False):
    return {"seq": seq, "event_id": f"e{seq}", "message_id": str(seq), "ts": at,
            "user_id": uid, "nickname": name, "text": text, "self_id": "bot",
            "is_bot": bot, "at_targets": list(target), "reply_to": reply}


class GroupThreadTests(unittest.TestCase):
    def setUp(self):
        # Invented names and account IDs with the same message/role structure
        # as the reported COS outing. The participant can use a different card.
        self.aliases = {"小满": "guest", "阿岑": "companion", "群昵称": "companion"}
        self.rows = [
            chat(1, "companion", "群昵称", "来陪我出c逛街明天", 5, target=("guest",)),
            chat(2, "observer", "旁观者", "我也想出C逛街了", 55),
            chat(3, "organizer", "招呼人", "出", 1000, target=("guest",)),
            chat(4, "organizer", "招呼人", "陪你逛街", 1005),
            chat(5, "companion", "群昵称", "那我呢", 1013),
            chat(6, "bot", "机器人", "你排第二，姐姐第一", 1023, bot=True),
            chat(7, "organizer", "招呼人", "你也出", 1025),
            chat(8, "organizer", "招呼人", "阿岑陪你", 1027),
            chat(9, "companion", "群昵称", "[图片]", 1046),
            chat(10, "observer", "旁观者", "[图片]", 1105),
            chat(11, "companion", "群昵称", "阿岑要爽上班", 1155),
            chat(12, "companion", "群昵称", "[图片]", 1156),
            chat(13, "organizer", "招呼人", "下班逛", 1172),
        ]

    def at(self, seq, *, rows=None, aliases=None):
        rows = self.rows if rows is None else rows
        event = next(row for row in rows if row["seq"] == seq)
        return state.for_group_reply("test", rows, event["text"], speaker_id=event["user_id"],
                                     speaker_nick=event["nickname"], seq=seq,
                                     aliases=self.aliases if aliases is None else aliases)

    def test_bind_named_companion_and_split_at_recipient(self):
        for seq, kind in ((11, "schedule"), (13, "reschedule")):
            with self.subTest(seq=seq):
                projected = self.at(seq)
                plan = projected["group_plan"]
                self.assertEqual(kind, plan["kind"])
                self.assertEqual(("阿岑", "companion"), (plan["subject"], plan["companion_id"]))
                self.assertEqual(("小满", "guest"), (plan["beneficiary"], plan["beneficiary_id"]))
                self.assertEqual("逛街", plan["activity_name"])
                self.assertTrue(plan["cosplay"])
                self.assertEqual("observer", plan["stance"])
                self.assertNotIn("bot", plan["participant_ids"])
                self.assertEqual(plan["event_ids"], projected["topic"]["event_ids"])
                self.assertIn("围观群友", state.render_support(projected))
        self.assertEqual("organizer", self.at(13)["group_plan"]["speaker_id"])

    def test_explicit_quote_overrides_the_earlier_addressee(self):
        rows = deepcopy(self.rows)
        rows[7]["reply_to"] = "2"
        plan = self.at(11, rows=rows)["group_plan"]
        self.assertEqual(("旁观者", "observer"), (plan["beneficiary"], plan["beneficiary_id"]))

    def test_missing_alias_preserves_id_without_inventing_name(self):
        plan = self.at(11, aliases={})["group_plan"]
        self.assertEqual("guest", plan["beneficiary_id"])
        self.assertEqual("", plan["beneficiary"])

    def test_media_segment_neither_changes_the_speaker_nor_erases_schedule(self):
        rows = deepcopy(self.rows)
        rows[10]["text"] += " [图片]"
        self.assertEqual("阿岑", self.at(11, rows=rows)["group_plan"]["subject"])

    def test_same_alias_on_two_members_cannot_identify_the_companion(self):
        rows = deepcopy(self.rows)
        rows[9]["nickname"] = "阿岑"
        self.assertEqual({}, self.at(11, rows=rows)["group_plan"])

    def test_first_person_belongs_to_the_writer_of_each_fragment(self):
        rows = [chat(1, "companion", "阿岑", "我来陪你出cos逛街", 10, target=("guest",)),
                chat(2, "bystander", "旁观者", "我得上班啦", 12),
                chat(3, "companion", "阿岑", "我得上班啦", 14)]
        self.assertEqual({}, self.at(2, rows=rows)["group_plan"])
        plan = self.at(3, rows=rows)["group_plan"]
        self.assertEqual(("阿岑", "小满"), (plan["subject"], plan["beneficiary"]))

    def test_reject_unrelated_subthreads_and_cancelled_arrangements(self):
        for replacement, text in (("unrelated", "下班逛"), ("organizer", "下班逛展")):
            rows = deepcopy(self.rows)
            rows[-1].update(user_id=replacement, text=text)
            self.assertEqual({}, self.at(13, rows=rows)["group_plan"])
        rows = self.rows[:12] + [chat(14, "companion", "群昵称", "算了", 1160), self.rows[-1]]
        self.assertEqual({}, self.at(13, rows=rows)["group_plan"])

    def test_same_roles_can_continue_another_activity_in_another_fixture(self):
        rows = [chat(1, "organizer", "招呼人", "阿岑陪小满开黑", 10),
                chat(2, "companion", "阿岑", "我得上班咯", 12),
                chat(3, "organizer", "招呼人", "下班再打游戏", 18)]
        plan = self.at(3, rows=rows)["group_plan"]
        self.assertEqual(("reschedule", "打游戏", "小满"),
                         (plan["kind"], plan["activity_name"], plan["beneficiary"]))

    def test_ignore_next_message_after_reply_target_and_previous_bot_guesses(self):
        snapshot = self.at(11)
        window = state.render_group_window(snapshot)
        self.assertNotIn("下班逛", window)
        self.assertNotIn("姐姐第一", window)
        self.assertIn("小满", state.render_support(snapshot))

    def test_observer_output_cannot_accept_the_invite_or_swap_roles(self):
        projected = self.at(13)
        bad = [
            "行，那等阿岑下班一起。",
            "我们下班一起去逛街。",
            "阿岑下班后我陪小满逛街。",
            "那我下班和小满去逛街。",
            "阿岑下班陪你逛街。",
            "小满陪阿岑出 C 逛街吧。",
            "小满下班陪阿岑去逛街。",
            "小林下班后陪小满逛街。",
            "阿岑下班陪小林逛街。",
            "那阿岑和小满几点碰头？",
            "下班逛也行，就是别太累着。",
        ]
        for draft in bad:
            with self.subTest(draft=draft):
                self.assertTrue(state.group_plan_conflict(projected, draft))
        for draft in ("好耶，阿岑下班还能陪小满出 C 逛街！", state.group_plan_fallback(projected)):
            self.assertFalse(state.group_plan_conflict(projected, draft))

    def test_candidates_strip_whitespace_and_reject_torn_json_leaks(self):
        from tingxian import candidates as cand

        self.assertEqual(["第一句", "第二句"], cand.read_reply('好的：\n{"a": " 第一句 ", "b": " 第二句 "}'))
        self.assertEqual(["完整一句"], cand.read_reply('嗯，\n{"a": "完整一句", "b": "半截没写完'))
        self.assertEqual([], cand.read_reply('{"a": "半截'))
        self.assertEqual([], cand.read_reply('思考过程… "a": "半截'))
        self.assertEqual(["一", "二"], cand.read_reply("**a**：一\n**b**：二"))
        self.assertEqual(["正常回复"], cand.read_reply("  正常回复  "))
