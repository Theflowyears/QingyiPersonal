import asyncio
from collections import deque
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bot'))
import qq_openclaw_bridge as b
import ceylan_control_runtime as ctl


class GroupDecisionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gid = '771144'
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        b.group_message_cache.pop(self.gid, None)
        b._GROUP_SPEAK.pop(self.gid, None)
        b.group_last_periodic_seq.pop(self.gid, None)
        for d in (b.group_message_cache, b._GROUP_SPEAK, b.group_last_periodic_seq,
                  b._auto_reply_state):
            self.addCleanup(d.pop, self.gid, None)
        for p in (patch.dict(os.environ, {'DATA_DIR': self.tmp.name}),
                  patch.object(b, 'save_periodic_state', lambda: None),
                  patch.object(b, 'GROUP_AUTO_REPLY_ENABLED', True),
                  patch.dict(ctl.OPTIONS, {'patrol_enabled': True}),
                  patch('draw_flow.has_pending', return_value=False),
                  patch.object(b, '_group_aliases', return_value={'阿戊':'9000000004','阿甲':'9000000003'})):
            p.start()
            self.addCleanup(p.stop)
        gate = patch.object(b, 'GROUP_AUTO_REPLY_DEBOUNCE', 0)
        gate.start()
        self.addCleanup(gate.stop)

    def rows(self, text='阿戊棒棒！'):
        b.group_message_cache[self.gid] = deque([
            {'seq': 1, 'ts': time.time(), 'time':'21:14:22','user_id':'BOT',
             'text':'姐姐别怕，我现在脑子清醒得很。','is_bot':True},
            {'seq': 2, 'ts': time.time(), 'time':'21:14:34','user_id':'9000000003',
             'nickname':'烤苕皮！','text':text,'is_bot':False,'self_id':'9',
             'image_urls':[],'at_targets':[]}])

    async def test_third_party_praise_is_consumed_without_generation(self):
        self.rows()
        with patch.object(b, 'call_openclaw', new=AsyncMock()) as model:
            sent = await b._evaluate_group_turn(None, self.gid, source='patrol')
        self.assertFalse(sent)
        self.assertEqual(model.await_count, 0)
        self.assertEqual(b.group_last_periodic_seq[self.gid], 2)

    async def test_auto_and_patrol_consume_one_opportunity_once(self):
        self.rows('清漪，你觉得这个问题怎么解？')
        b.group_message_cache[self.gid][-1]['at_targets'] = ['9']
        ws = type('Wire', (), {'send': AsyncMock()})()
        async def decision(*args, **kwargs):
            await asyncio.sleep(0)
            return '{"reply":true,"target_seq":2,"reason":"她被问到"}'
        async def send(*args, **kwargs):
            b.record_bot_group_message(self.gid, '先把条件列出来。')
            return True
        with patch.object(b, 'call_openclaw', side_effect=decision), \
             patch.object(b, 'ask_openclaw', new=AsyncMock(return_value='先把条件列出来。')) as answer, \
             patch.object(b, 'send_group_msg', side_effect=send):
            await asyncio.gather(b._evaluate_group_turn(ws,self.gid,'auto'),
                                 b._evaluate_group_turn(ws,self.gid,'patrol'))
        self.assertEqual(answer.await_count, 1)

    async def test_trailing_bot_reply_does_not_consume_a_newer_human_question(self):
        self.rows('这个算法有什么优点？')
        b.group_last_periodic_seq[self.gid] = 1
        b.group_message_cache[self.gid].append(
            {'seq':3,'ts':time.time(),'user_id':'BOT','is_bot':True,
             'target_seq':1,'text':'这是回答前一人的。'})
        with patch.object(b,'call_openclaw',new=AsyncMock(return_value='{"reply":false,"target_seq":2}')) as model:
            await b._evaluate_group_turn(None,self.gid)
        self.assertEqual(model.await_count,1)

    async def test_arriving_new_topic_invalidates_old_candidate(self):
        self.rows('这个算法有什么优点？')
        async def decide(*args, **kwargs):
            b.group_message_cache[self.gid].append(
                {'seq':3,'ts':time.time(),'user_id':'1000000001','text':'换个话题','is_bot':False})
            return '{"reply":true,"target_seq":2,"reason":"问题"}'
        with patch.object(b, 'call_openclaw', side_effect=decide), \
             patch.object(b, 'ask_openclaw', new=AsyncMock()) as answer:
            self.assertFalse(await b._evaluate_group_turn(None, self.gid))
        self.assertEqual(answer.await_count, 0)

    async def test_picture_reaction_does_not_replace_the_selected_schedule_message(self):
        self.rows("小林要爽上班")
        cache = b.group_message_cache[self.gid]
        cache[-1]["message_id"] = 2
        cache.append({**cache[-1], "seq": 3, "message_id": 3, "text": "[图片]",
                      "image_urls": ["synthetic-fixture.gif"]})
        proposal = '{"reply":true,"target_seq":2,"topic_note":"串台的旧话题"}'
        with patch.object(b, 'call_openclaw', AsyncMock(return_value=proposal)) as model, \
             patch.object(b, 'ask_openclaw', AsyncMock(return_value='那得看看几点下班了。')) as answer, \
             patch.object(b, 'send_group_msg', AsyncMock(return_value=True)):
            self.assertTrue(await b._evaluate_group_turn(None, self.gid))
        arbitration = model.await_args.args[0][-1]["content"]
        self.assertIn("#2 【当前】", arbitration)
        self.assertNotIn("#3", arbitration)
        self.assertEqual(answer.await_args.args[1], "小林要爽上班")
        self.assertEqual(answer.await_args.kwargs["image_urls"], [])
        self.assertNotIn("context_note", answer.await_args.kwargs)

    async def test_public_group_schedule_uses_only_the_reply_model(self):
        self.rows("小林要爽上班")
        cache = b.group_message_cache[self.gid]
        last = cache[-1]
        cache.clear()
        for index, actor, spoken in [
            (1, "9000000007", "我也想出C逛街了"), (2, "9000000006", "陪你逛街"),
            (3, "9000000006", "小林陪你"), (4, last["user_id"], last["text"]),
            (5, last["user_id"], "[图片]"),
        ]:
            cache.append({**last, "seq": index, "message_id": index, "user_id": actor, "text": spoken})
        with patch.object(b, 'call_openclaw', AsyncMock()) as arbiter, \
             patch.object(b, 'ask_openclaw', AsyncMock(return_value='那得看看还能不能一起去。')) as answer, \
             patch.object(b, 'send_group_msg', AsyncMock(return_value=True)):
            self.assertTrue(await b._evaluate_group_turn(None, self.gid))
        arbiter.assert_not_awaited()
        answer.assert_awaited_once()
        self.assertEqual(answer.await_args.args[1], "小林要爽上班")

    async def test_public_schedule_debounces_quickly_and_ignores_a_following_reaction(self):
        self.rows("小林要爽上班")
        cache = b.group_message_cache[self.gid]
        last = cache.pop()
        cache.extend([
            {**last, "seq": 2, "user_id": "9000000007", "text": "我也想出C逛街了"},
            {**last, "seq": 3, "user_id": "9000000006", "text": "陪你逛街"},
            {**last, "seq": 4, "user_id": "9000000006", "text": "小林陪你"},
            {**last, "seq": 5},
        ])

        async def draft(*args, **kwargs):
            cache.append({**last, "seq": 6, "text": "[图片]"})
            return "那得看看还能不能一起去。"

        with patch.object(b, "GROUP_AUTO_REPLY_DEBOUNCE", 2), \
             patch.object(b, 'ask_openclaw', side_effect=draft), \
             patch.object(b, 'call_openclaw', AsyncMock()) as arbiter, \
             patch.object(b, 'send_group_msg', AsyncMock(return_value=True)):
            self.assertEqual(0.35, b._auto_group_debounce(self.gid))
            last["ts"] = time.time() - 1
            for row in list(cache)[1:]:
                row["ts"] = last["ts"]
            b._auto_reply_state[self.gid] = {"debounce": 0.35}
            self.assertTrue(await b._evaluate_group_turn(None, self.gid))
        arbiter.assert_not_awaited()

    def weather_event(self, segments, *, message_id=15):
        return {"self_id": "9", "user_id": "9000000003", "group_id": self.gid,
                "message_id": message_id, "sender": {"nickname": "阿甲"}, "message": segments}

    async def test_weather_mention_and_quote_use_the_shared_reply(self):
        import life_line

        key = "group-" + self.gid
        self.addCleanup(b.histories.pop, key, None)
        self.addCleanup(b._PENDING_DELIVERIES.pop, key, None)
        question = {"type": "text", "data": {"text": "今天你那天气怎么样呀"}}
        for kind in ("mention", "quote"):
            with self.subTest(kind=kind):
                if kind == "quote":
                    b.group_message_cache[self.gid] = deque([
                        {"seq": 1, "ts": time.time(), "message_id": 10, "user_id": "BOT",
                         "is_bot": True, "text": "我这边刚起风了。"}
                    ])
                    head = {"type": "reply", "data": {"id": "10"}}
                else:
                    head = {"type": "at", "data": {"qq": "9"}}
                with patch.dict(os.environ, {"MASTER_WEATHER_CITY": "厦门"}), \
                     patch.object(b, "MASTER_QQ_IDS", {"9000000003"}), \
                     patch.object(b, "AUTO_QUOTE_REPLY", False), \
                     patch.object(life_line, "get_ambient_weather", return_value={"city": "香港", "now_temp": 22}), \
                     patch.object(b, "_fetch_weather", AsyncMock()) as lookup, \
                     patch.object(b, "call_openclaw", AsyncMock()) as model, \
                     patch.object(b, "send_group_msg", AsyncMock(return_value=True)) as group_send:
                    await b.handle_group_message(None, self.weather_event([head, question]))
                group_send.assert_awaited_once()
                answer = group_send.await_args.args[3]
                self.assertTrue(answer.startswith("我这边（香港），现在 22℃"), answer)
                self.assertNotIn("厦门", answer)
                self.assertEqual(group_send.await_args.kwargs["reply_profile"], "task")
                lookup.assert_not_awaited()
                model.assert_not_awaited()

    async def test_other_group_recipient_does_not_trigger_weather_reply(self):
        event = self.weather_event([{"type": "at", "data": {"qq": "9000000004"}},
                                   {"type": "text", "data": {"text": "你那天气怎么样？"}}])
        with patch.object(b, "_fetch_weather", AsyncMock()) as lookup, \
             patch.object(b, "send_group_msg", AsyncMock()) as send:
            await b.handle_group_message(None, event)
        lookup.assert_not_awaited()
        send.assert_not_awaited()

    async def test_group_can_compare_a_city_reported_in_that_message(self):
        import life_line

        key = "group-" + self.gid
        self.addCleanup(b.histories.pop, key, None)
        self.addCleanup(b._PENDING_DELIVERIES.pop, key, None)
        event = self.weather_event([{"type": "at", "data": {"qq": "9"}},
                                   {"type": "text", "data": {"text": "我在厦门，今天你那天气怎么样呀"}}])
        with patch.object(b, "AUTO_QUOTE_REPLY", False), \
             patch.object(life_line, "get_ambient_weather", return_value={"city": "香港", "now_temp": 22}), \
             patch.object(b, "_fetch_weather", AsyncMock(return_value={"city": "厦门", "now_temp": 10})) as fetch, \
             patch.object(b, "send_group_msg", AsyncMock(return_value=True)) as send:
            await b.handle_group_message(None, event)
        fetch.assert_awaited_once_with("厦门", session="group:" + self.gid, visibility="group")
        answer = send.await_args.args[3]
        self.assertLess(answer.index("22℃"), answer.index("10℃"))
        self.assertIn("穿暖一点", answer)

    async def test_addressed_group_voice_preserves_weather_subject(self):
        import life_line
        import tts

        key = "group-" + self.gid
        self.addCleanup(b.histories.pop, key, None)
        self.addCleanup(b._PENDING_DELIVERIES.pop, key, None)
        event = self.weather_event([{"type": "at", "data": {"qq": "9"}},
                                   {"type": "record", "data": {"file": "voice-fixture.wav"}}])
        with patch.object(b, "transcribe_voice_segments", AsyncMock(return_value="你那边天气怎么样？")), \
             patch.object(b, "_should_reply_by_voice", return_value=True), \
             patch.object(life_line, "get_ambient_weather", return_value={"city": "香港", "now_temp": 22}), \
             patch.object(b, "call_openclaw", AsyncMock()) as model, \
             patch.object(tts, "synth", AsyncMock(return_value={"ok": True, "path": "voice-fixture.wav"})) as synth, \
             patch.object(b, "_send_voice_file", AsyncMock(return_value=True)) as send:
            await b.handle_group_message(None, event)
        synth.assert_awaited_once()
        self.assertTrue(synth.await_args.args[0].startswith("我这边"))
        self.assertIn("22℃", synth.await_args.args[0])
        send.assert_awaited_once()
        model.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
