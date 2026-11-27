import os
os.environ['QQ_DRY_RUN'] = '1'
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bot'))
import qq_openclaw_bridge as b
import self_model as sm
import trigger_ledger as ledger


class RuntimeOutboxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, DATA_DIR=self.tmp.name, PERSONA_DATA_DIR='', QQ_DRY_RUN='1')
        env.start()
        self.addCleanup(env.stop)
        ledger.reset()
        ledger.capture('private:19')
        self.original_wire = b._chat_response
        wire = patch.object(b, '_chat_response', AsyncMock())
        self.addCleanup(wire.stop)
        wire.start()
        dry_run = patch.object(b, 'QQ_DRY_RUN', False)
        self.addCleanup(dry_run.stop)
        dry_run.start()

    async def test_unknown_never_resends(self):
        ledger.note('private:19', sm.record_event('private_message', dedupe='trigger-a'))
        ledger.capture('private:19')
        with patch.object(b, '_chat_response', AsyncMock(return_value=None)) as call:
            for _ in range(2):
                self.assertFalse(await b._submit_chat(None, 'send_private_msg', {'user_id':19}))
        self.assertEqual(call.await_count, 1)

    async def test_later_turn_can_send_identical_payload(self):
        with patch.object(b, '_chat_response', AsyncMock(return_value={'retcode':0})) as call:
            for event in ('a', 'b'):
                ledger.reset()
                ledger.note('private:19', event)
                ledger.capture('private:19')
                self.assertTrue(await b._submit_chat(None, 'send_private_msg', {'user_id':19}))
        self.assertEqual(call.await_count, 2)

    async def test_final_delivery_sanitizes_quoted_text_and_keeps_reply_segment(self):
        params = {'group_id': 23, 'message': [
            {'type': 'reply', 'data': {'id': 'fake'}},
            {'type': 'text', 'data': {'text': '【当前这条消息】说话人QQ=TEST\n你好。'}},
        ]}
        with patch.object(b, '_chat_response', AsyncMock(return_value={'retcode': 0})) as wire:
            self.assertTrue(await b._submit_chat(None, 'send_group_msg', params))
        sent = wire.await_args.args[2]['message']
        self.assertEqual(sent[0], params['message'][0])
        self.assertEqual(sent[1]['data']['text'], '你好。')

    async def test_dry_run_never_submits_raw_quote(self):
        params = {'group_id': 23, 'message': [{'type': 'text', 'data': {'text': '你好。'}}]}
        with patch.object(b, 'QQ_DRY_RUN', True), patch.object(b, '_chat_response', AsyncMock()) as wire:
            self.assertFalse(await b._submit_chat(None, 'send_group_msg', params))
        wire.assert_not_awaited()

    async def test_first_receipt_uses_arrival_and_counts_only_once(self):
        import reply_latency
        import time
        params = {'user_id': 19, 'message': '你好。'}
        with reply_latency.track('private:19', time.monotonic() - 3):
            with patch.object(b, '_chat_response', AsyncMock(return_value={'retcode': 0})):
                self.assertTrue(await b._submit_chat(None, 'send_private_msg', params, logical_key='first'))
                self.assertTrue(await b._submit_chat(None, 'send_private_msg', params, logical_key='second'))
        stats = reply_latency.summary()['kinds']['chat']
        self.assertEqual(stats['n'], 1)
        self.assertEqual(stats['over'], 1)
        self.assertGreaterEqual(stats['p50'], 3)

    async def test_exception_is_unknown_receipt(self):
        with patch.object(b, '_chat_response', AsyncMock(side_effect=OSError('wire'))):
            self.assertFalse(await b._submit_chat(None, 'send_private_msg', {'user_id':19}, logical_key='exception'))
        self.assertEqual(sm.get_outbox('exception')['state'], 'unknown')

    async def test_malformed_or_async_wire_result_is_never_a_definite_failure(self):
        for index, response in enumerate(({}, [], {"status": "async", "retcode": 1},
                                          {"retcode": False}, {"status": "ok", "retcode": 1})):
            key = "unconfirmed-" + str(index)
            with patch.object(b, "_chat_response", AsyncMock(return_value=response)) as wire:
                for _ in range(2):
                    self.assertFalse(await b._submit_chat(
                        None, "send_private_msg", {"user_id": 19}, logical_key=key))
            self.assertEqual(wire.await_count, 1)
            self.assertEqual(sm.get_outbox(key)["state"], "unknown")

    async def test_wire_acceptance_survives_receipt_storage_exception(self):
        params = {"user_id": 19, "message": "你好。"}
        with patch.object(b, "_chat_response", AsyncMock(return_value={"retcode": 0})) as wire, \
             patch.object(sm, "record_outbox_receipt", side_effect=OSError("disk")):
            self.assertTrue(await b._submit_chat(None, "send_private_msg", params, logical_key="disk"))
            self.assertFalse(await b._submit_chat(None, "send_private_msg", params, logical_key="disk"))
        wire.assert_awaited_once()

    async def test_quote_never_sends_unquoted_when_recording_fails_after_acceptance(self):
        event = {"message_id": 10, "sender": {"nickname": "甲"}}
        with patch.object(b, "AUTO_QUOTE_REPLY", True), \
             patch.object(b, "ask_openclaw", AsyncMock(return_value="谷雨是视频片名。")), \
             patch.object(b, "_chat_response", AsyncMock(return_value={"retcode": 0})) as wire, \
             patch.object(b, "record_bot_group_message", side_effect=OSError("disk")), \
             patch.object(b, "send_group_msg", AsyncMock()) as fallback:
            await b._direct_group_reply_locked(None, event, "23", "19", "它叫什么？",
                                               [], True, 10, None)
        wire.assert_awaited_once()
        fallback.assert_not_awaited()

    async def test_deny_blocks_effect(self):
        sm.record_consent('19', 'send_private_msg', 'deny', 'explicit refusal')
        with patch.object(b, '_chat_response', AsyncMock()) as call:
            self.assertFalse(await b._submit_chat(None, 'send_private_msg', {'user_id':19}))
        call.assert_not_awaited()

    def test_evidence_snapshot_does_not_follow_arrivals(self):
        original = sm.record_event('private_message', dedupe='input')
        ledger.note('private:19', original)
        ledger.capture('private:19')
        ledger.note('private:19', sm.record_event('private_message', dedupe='later'))
        self.assertEqual(b._action_evidence('private:19'), [original])

    def test_absent_input_does_not_use_another_tasks_generation_request(self):
        sm.record_event("generation_request", source="llm_router", session="private:28")
        self.assertEqual(b._action_evidence("private:19"), [])

    async def test_multipart_action_not_accepted_after_first_chunk(self):
        aid = sm.record_action('dm', state='generated', target_qq='19', text='whole')
        whole = {'text': 'whole'}
        with patch.object(b, '_chat_response', AsyncMock(side_effect=[{'retcode':0}, None])), patch.object(sm, 'mark_action', wraps=sm.mark_action) as mark:
            self.assertTrue(await b._submit_chat(None, 'send_private_msg', {'user_id':19, 'chunk':0}, aid,
                            logical_key='multi', part=0, parts=2, delivery_payload=whole))
            self.assertNotIn('accepted', [c.args[1] for c in mark.call_args_list])
            self.assertFalse(await b._submit_chat(None, 'send_private_msg', {'user_id':19, 'chunk':1}, aid,
                             logical_key='multi', part=1, parts=2, delivery_payload=whole))
        self.assertEqual(sm.get_outbox('multi')['state'], 'partial')
        self.assertEqual(mark.call_args_list[-1].args[1], 'unknown')

    async def test_raw_socket_uses_response_waiter(self):
        import napcat_channel as nc
        with patch.object(nc.channel, 'ws', None), patch.object(b, 'onebot_call', AsyncMock(return_value=None)) as waiter:
            self.assertIsNone(await self.original_wire(object(), 'send_private_msg', {}))
        waiter.assert_awaited_once()
