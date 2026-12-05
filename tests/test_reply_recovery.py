import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

import reply_recovery


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    def test_group_topic_uses_original_quote_and_speaker(self):
        source = {"seq": 3, "message_id": 10, "user_id": "1"}
        unrelated = {"seq": 4, "message_id": 11, "user_id": "2"}
        self.assertTrue(reply_recovery.group_topic_live([source, unrelated], 10, 3, "1"))
        self.assertFalse(reply_recovery.group_topic_live([source, {**unrelated, "reply_to": 10}], 10, 3, "1"))
        self.assertFalse(reply_recovery.group_topic_live([source, {**unrelated, "user_id": "1"}], 10, 3, "1"))
        self.assertTrue(reply_recovery.valid_time(100, now=160))
        self.assertFalse(reply_recovery.valid_time(100, now=160.001))

    async def test_one_attempt_checks_topic_again_after_generation(self):
        generation = AsyncMock(return_value="补来的正文。")
        delivery = AsyncMock(return_value=True)
        arrival = time.monotonic() - 4
        self.assertEqual("accepted", await reply_recovery.once(arrival, generation, lambda: True, delivery))
        generation.assert_awaited_once()
        delivery.assert_awaited_once_with("补来的正文。")
        eligibility = iter([True, True, False])
        delivery.reset_mock()
        self.assertEqual("cancelled", await reply_recovery.once(arrival, generation, lambda: next(eligibility), delivery))
        delivery.assert_not_awaited()
        generation.reset_mock()
        self.assertEqual("cancelled", await reply_recovery.once(arrival - 60, generation, lambda: True, delivery))
        generation.assert_not_awaited()

    async def test_qq_private_and_group_schedule_without_waiting_bubble(self):
        import qq_openclaw_bridge as bridge
        import reply_latency

        for group_id in (None, "44"):
            with self.subTest(group_id=group_id):
                scope = "private:11" if group_id is None else "group:44"
                key = "private-user-11" if group_id is None else "group-44"
                group = [] if group_id is None else [{"seq": 1, "message_id": 12, "user_id": "11"},
                                                       {"seq": 2, "user_id": "99"}]
                tasks = []
                with reply_latency.track(scope, time.monotonic() - 4) as timing, \
                        patch.object(bridge, "_spawn", side_effect=lambda coro: tasks.append(asyncio.create_task(coro))), \
                        patch.object(bridge, "_consent_blocks", return_value=False), \
                        patch.object(bridge, "_already_delivered", return_value=False), \
                        patch.object(bridge, "_submit_chat", AsyncMock(return_value=True)) as submit, \
                        patch.object(bridge, "_record_delivered"), patch.object(bridge, "record_bot_group_message"), \
                        patch.object(bridge, "_mark_spoke"), \
                        patch.dict(bridge.group_message_cache, {"44": group}):
                    timing.recover = AsyncMock(return_value="我查到原书签在柜里。")
                    self.assertTrue(bridge._schedule_qq_recovery(object(), key, "11", 12, [],
                                                                group_id=group_id, sequence=1))
                    submit.assert_not_awaited()
                    await asyncio.gather(*tasks)
                    submit.assert_awaited_once()
                    timing.recover.assert_awaited_once()
                    action, params = submit.await_args.args[1:3]
                    if group_id is not None:
                        self.assertEqual(("send_group_msg", 44), (action, params["group_id"]))
                        self.assertEqual({"type": "reply", "data": {"id": "12"}}, params["message"][0])
                    else:
                        self.assertEqual(("send_private_msg", 11), (action, params["user_id"]))
