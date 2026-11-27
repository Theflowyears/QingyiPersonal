import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bot'))
import qq_openclaw_bridge as b


class VersionTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_private_fragment_stops_stale_generated_reply(self):
        uid='774466';key='private-user-'+uid
        self.addCleanup(b._TURN_VERSIONS.pop,key,None)
        b._TURN_VERSIONS[key]=1
        async def model(*args,**kwargs):
            b._TURN_VERSIONS[key]=2
            return '这句已过时，别发。'
        event={'user_id':uid,'self_id':9,'sender':{'nickname':'甲'},'message_id':1,
               'message':[{'type':'text','data':{'text':'我想想'}}]}
        with patch.object(b,'ask_openclaw',side_effect=model), \
             patch.object(b,'send_private_msg',new=AsyncMock()) as send, \
             patch.object(b,'handle_sticker_command',new=AsyncMock(return_value=False)), \
             patch.object(b,'_maybe_cancel_draw',new=AsyncMock(return_value=False)), \
             patch.object(b,'handle_draw_command',new=AsyncMock(return_value=False)), \
             patch.object(b,'handle_sing_command',new=AsyncMock(return_value=False)), \
             patch.object(b,'handle_voice_command',new=AsyncMock(return_value=False)), \
             patch('affection.judge_and_bump',return_value=(0,'')),patch('affection.set_nick'), \
             patch('self_model.record_event'):
            await b._handle_private_message(None,event)
        self.assertEqual(send.await_count,0)


    async def test_followup_keeps_unanswered_question_and_original_evidence(self):
        import private_inbox
        import trigger_ledger

        uid = "774467"
        key = "private-user-" + uid
        self.addCleanup(b._TURN_VERSIONS.pop, key, None)
        started = asyncio.Event()
        proceed = asyncio.Event()
        calls = []
        delivered = []

        def incoming(mid, text):
            return {"user_id": uid, "self_id": "9", "message_id": mid,
                    "raw_message": text, "message": text}

        async def model(user_key, text, **_kwargs):
            calls.append((text, b._TURN_CONTEXT.get()["input_event_ids"]))
            if len(calls) == 1:
                started.set()
                await proceed.wait()
                raise TimeoutError("old request failed after follow-up")
            return "你问的是谷雨里出现的那个人。"

        async def send(_ws, target, text, **_kwargs):
            delivered.append((target, text, trigger_ledger.captured("private:" + uid)))
            return True

        with patch.object(private_inbox, "_QUIET_SECONDS", 0.001), \
             patch.object(b, "_record_private_observation", side_effect=lambda ev: f"e{ev['message_id']}"), \
             patch.object(b, "ask_openclaw", side_effect=model), \
             patch.object(b, "send_private_msg", side_effect=send), \
             patch.object(b, "handle_sticker_command", AsyncMock(return_value=False)), \
             patch.object(b, "_maybe_cancel_draw", AsyncMock(return_value=False)), \
             patch.object(b, "handle_draw_command", AsyncMock(return_value=False)), \
             patch.object(b, "handle_sing_command", AsyncMock(return_value=False)), \
             patch.object(b, "handle_voice_command", AsyncMock(return_value=False)), \
             patch("affection.judge_and_bump", return_value=(0, "")), patch("affection.set_nick"):
            first = asyncio.create_task(b.handle_private_message(None, incoming(1, "周海洋是谁啊")))
            await asyncio.wait_for(started.wait(), 5)
            second = asyncio.create_task(b.handle_private_message(None, incoming(2, "就是视频里那个")))
            await asyncio.sleep(0)
            proceed.set()
            await asyncio.wait_for(asyncio.gather(first, second), 5)

        self.assertEqual(calls, [("周海洋是谁啊", ["e1"]),
                                 ("周海洋是谁啊\n就是视频里那个", ["e1", "e2"])])
        self.assertEqual(delivered, [(uid, "你问的是谷雨里出现的那个人。", ["e1", "e2"])])


if __name__=='__main__':unittest.main()
