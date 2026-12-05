# -*- coding: utf-8 -*-
"""Unit tests for the holistic message relay ('传话筒') module."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import affection  # noqa: E402
import member_memory  # noqa: E402
import message_relay  # noqa: E402


class MessageRelayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self._old_data = os.environ.get("DATA_DIR")
        self._old_rel = os.environ.get("RELATIONSHIP_NOTES")
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ["RELATIONSHIP_NOTES"] = "狐狸与铃兰是情侣;五月与阿衍是情侣"
        self.addCleanup(self._restore_env)

        member_memory.PROFILE_FILE = os.path.join(self._tmp.name, "memory", "member_profiles.json")
        member_memory._cache.update({"data": None, "ts": 0.0})
        affection._nicks.clear()
        affection._nicks_loaded = False
        affection._cd["data"] = None
        message_relay._PENDING_RELAYS.clear()

        member_memory.set_call("9230", "1001", "铃兰")
        member_memory.set_call("9230", "1002", "狐狸")
        member_memory.set_call("9230", "1003", "阿衍")
        member_memory.set_call("9230", "1004", "五月")
        member_memory.note("9230", "1001", "小罐", "早点休息")
        member_memory.note("9230", "1002", "狐狸罐罐白", "想她了")
        affection.set_score("1001", 99)
        affection.set_score("1002", 97)
        affection.set_score("1003", 28)

    def _restore_env(self):
        if self._old_data is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = self._old_data
        if self._old_rel is None:
            os.environ.pop("RELATIONSHIP_NOTES", None)
        else:
            os.environ["RELATIONSHIP_NOTES"] = self._old_rel
        message_relay._PENDING_RELAYS.clear()

    def test_detect_request_and_negative_guards(self):
        req = message_relay.detect_request(
            "小深，帮我给铃兰带句话，晚上别熬夜了",
            bot_names=("小深", "清漪"),
        )
        self.assertIsNotNone(req)
        self.assertEqual("铃兰", req["target_raw"])
        self.assertEqual("晚上别熬夜了", req["content"])

        req2 = message_relay.detect_request("替我跟阿衍说一声：今晚打不打肉鸽")
        self.assertIsNotNone(req2)
        self.assertEqual("阿衍", req2["target_raw"])
        self.assertIn("今晚打不打肉鸽", req2["content"])

        for bad in (
            "别跟铃兰说这个",
            "我已经告诉阿衍了",
            "帮我查一下咸酪碎银子",
            "帮我画一张小猫",
        ):
            self.assertIsNone(message_relay.detect_request(bad), bad)

    def test_resolve_target_handles_self_bot_unknown_ambiguous_and_not_friend(self):
        self.assertEqual(
            "self",
            message_relay.resolve_target("狐狸", sender_uid="1002")["reason"],
        )
        self.assertEqual(
            "bot",
            message_relay.resolve_target("9999", sender_uid="1002", bot_qq_uid="9999")["reason"],
        )
        self.assertEqual(
            "unknown",
            message_relay.resolve_target("不存在的人", sender_uid="1002")["reason"],
        )
        member_memory.set_call("9230", "1005", "小陈一号")
        member_memory.set_call("9230", "1006", "小陈二号")
        self.assertEqual(
            "ambiguous",
            message_relay.resolve_target("小陈", sender_uid="1001")["reason"],
        )
        res_nf = message_relay.resolve_target(
            "铃兰", sender_uid="1002", friends=[{"user_id": "1003", "nickname": "阿衍"}]
        )
        self.assertFalse(res_nf["ok"])
        self.assertEqual("not_friend", res_nf["reason"])

        res_ok = message_relay.resolve_target(
            "主人", sender_uid="1002", master_qq_ids={"1001"}, master_display_name="铃兰"
        )
        self.assertTrue(res_ok["ok"])
        self.assertEqual("1001", res_ok["uid"])

    async def test_couple_relay_accepts_and_delivers_with_attribution(self):
        send_dm = AsyncMock(return_value=True)
        model = AsyncMock(return_value=json.dumps({
            "decision": "accept",
            "reason": "情侣日常关心",
            "dm_text": "铃兰姐姐，狐狸让我给你带句话：晚上记得早点睡哦。",
            "sender_reply": "好啦，小情侣还让我跑腿~ 已经去小窗跟铃兰说啦。",
        }, ensure_ascii=False))
        friends = AsyncMock(return_value=[{"user_id": "1001", "nickname": "小罐"}])

        handled, reply = await message_relay.handle_relay(
            None,
            text="帮我给铃兰带句话，晚上早点睡",
            sender_uid="1002",
            sender_nick="狐狸",
            group_id="9230",
            call_model=model,
            send_private_fn=send_dm,
            get_friends_fn=friends,
            master_qq_ids={"1001"},
            master_display_name="铃兰",
        )
        self.assertTrue(handled)
        self.assertIn("铃兰", reply)
        send_dm.assert_awaited_once()
        self.assertEqual("1001", send_dm.await_args.args[1])
        self.assertIn("狐狸", send_dm.await_args.args[2])
        prompt_text = model.await_args.args[0][1]["content"]
        self.assertIn("狐狸与铃兰是情侣", prompt_text)

    async def test_cross_relationship_judged_by_content_refuses_provocation(self):
        send_dm = AsyncMock(return_value=True)
        model = AsyncMock(return_value=json.dumps({
            "decision": "refuse",
            "reason": "内容带挑衅容易起冲突",
            "dm_text": "",
            "sender_reply": "这种拱火的话本鱼可不替你传，要怼你自己去。",
        }, ensure_ascii=False))

        handled, reply = await message_relay.handle_relay(
            None,
            text="帮我跟阿衍说一句，他真是又菜又蠢",
            sender_uid="1001",
            sender_nick="铃兰",
            group_id="9230",
            call_model=model,
            send_private_fn=send_dm,
            master_qq_ids={"1001"},
            master_display_name="铃兰",
        )
        self.assertTrue(handled)
        self.assertIn("不替你传", reply)
        send_dm.assert_not_awaited()

    async def test_consent_block_wire_failure_and_dedupe(self):
        send_dm = AsyncMock(return_value=False)
        model = AsyncMock(return_value=json.dumps({
            "decision": "accept",
            "reason": "正常约游戏",
            "dm_text": "铃兰让我问你今晚来不来打一把。",
            "sender_reply": "已经帮你发给阿衍啦。",
        }, ensure_ascii=False))

        # Consent block
        handled_blk, reply_blk = await message_relay.handle_relay(
            None,
            text="帮我跟阿衍说今晚来打一把",
            sender_uid="1001",
            sender_nick="铃兰",
            group_id=None,
            call_model=model,
            send_private_fn=send_dm,
            consent_blocks_fn=lambda uid, act: uid == "1003",
        )
        self.assertTrue(handled_blk)
        self.assertIn("不能替你发", reply_blk)
        send_dm.assert_not_awaited()

        # Wire failure should NOT claim delivery or record dedupe
        handled_fail, reply_fail = await message_relay.handle_relay(
            None,
            text="帮我跟阿衍说今晚来打一把",
            sender_uid="1001",
            sender_nick="铃兰",
            group_id=None,
            call_model=model,
            send_private_fn=send_dm,
        )
        self.assertTrue(handled_fail)
        self.assertIn("没递出去", reply_fail)

        # Succeed now, then duplicate should be blocked without calling model again
        send_dm.return_value = True
        handled_ok, reply_ok = await message_relay.handle_relay(
            None,
            text="帮我跟阿衍说今晚来打一把",
            sender_uid="1001",
            sender_nick="铃兰",
            group_id=None,
            call_model=model,
            send_private_fn=send_dm,
        )
        self.assertTrue(handled_ok)
        self.assertEqual("已经帮你发给阿衍啦。", reply_ok)

        with patch.object(message_relay, "_TARGET_COOLDOWN_S", 0.0):
            handled_dup, reply_dup = await message_relay.handle_relay(
                None,
                text="帮我跟阿衍说今晚来打一把",
                sender_uid="1001",
                sender_nick="铃兰",
                group_id=None,
                call_model=model,
                send_private_fn=send_dm,
            )
            self.assertTrue(handled_dup)
            self.assertIn("不用重复传", reply_dup)

    async def test_pending_clarify_followed_by_confirmation(self):
        send_dm = AsyncMock(return_value=True)
        model = AsyncMock(side_effect=[
            json.dumps({
                "decision": "clarify",
                "reason": "先确认是否真要发",
                "dm_text": "",
                "sender_reply": "你确定要我这么跟阿衍说嘛？",
            }, ensure_ascii=False),
            json.dumps({
                "decision": "accept",
                "reason": "确认后发送",
                "dm_text": "铃兰让我告诉你她先去睡了。",
                "sender_reply": "行，我去告诉阿衍啦。",
            }, ensure_ascii=False),
        ])
        h1, r1 = await message_relay.handle_relay(
            None,
            text="帮我给阿衍带句话，我先睡了",
            sender_uid="1001",
            sender_nick="铃兰",
            group_id=None,
            call_model=model,
            send_private_fn=send_dm,
        )
        self.assertTrue(h1)
        self.assertIn("确定", r1)
        send_dm.assert_not_awaited()

        h2, r2 = await message_relay.handle_relay(
            None,
            text="去吧",
            sender_uid="1001",
            sender_nick="铃兰",
            group_id=None,
            call_model=model,
            send_private_fn=send_dm,
        )
        self.assertTrue(h2)
        self.assertIn("告诉阿衍", r2)
        send_dm.assert_awaited_once()
