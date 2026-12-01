import asyncio
import json
from collections import deque
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bot'))
import qq_openclaw_bridge as b


class NovelDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_user_message_prevents_repeating_proactive_question(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'DATA_DIR':tmp}):
            key='private-user-771166'
            b.histories[key]=deque([('assistant','最近忙啥呢？'),('user','刷抖音')],maxlen=24)
            self.addCleanup(b.histories.pop,key,None)
            with patch.object(b,'call_openclaw',new=AsyncMock(return_value='刷到什么有意思的了？')):
                result=await b._novel_answer('最近忙啥呢？','刷抖音',
                                           ['最近忙啥呢？'],[{'role':'user','content':'刷抖音'}])
            self.assertEqual(result,'刷到什么有意思的了？')

    def test_named_program_clip_is_a_lookup_candidate(self):
        self.assertTrue(b._should_web_search('刷到了后会友期的片段'))

    async def test_proactive_opener_uses_latest_actual_topic_across_groups(self):
        import proactive_dm

        now = time.time()
        groups = {
            'a': [{'user_id': '8001', 'ts': now-60, 'text': '我买了本新书', 'event_id': 'earlier'}],
            'b': [{'user_id': '8001', 'ts': now-20, 'text': '今天手冲咖啡酸得有点过头', 'event_id': 'topic'},
                  {'user_id': '8001', 'ts': now-1, 'text': '[sticker]', 'event_id': 'sticker'},
                  {'user_id': '8002', 'ts': now-1, 'text': '我明天开始学做蛋糕', 'event_id': 'other'}],
        }
        model = AsyncMock(return_value='你冲的是什么豆子？酸到皱脸那种吗？')
        send = AsyncMock(return_value=True)
        with patch.object(b, 'group_message_cache', groups), patch.object(b, '_resolve_ws', return_value=object()), \
                patch.object(b, 'call_openclaw', model), patch.object(b, 'send_private_msg', send), \
                patch.object(b, '_world_note'), patch.object(proactive_dm, 'done'):
            self.assertTrue(await b._send_friend_dm(object(), '8001', '茶友', '刚在群里说话', proactive_dm))
        messages = model.await_args.args[0]
        self.assertEqual(json.loads(messages[-1]['content'])['材料']['原话'], '今天手冲咖啡酸得有点过头')
        self.assertNotIn('刚在群里说话', messages[-1]['content'])
        self.assertNotIn('学做蛋糕', str(messages))
        self.assertEqual(send.await_args.kwargs['evidence'], ['topic'])


if __name__=='__main__':unittest.main()
