# -*- coding: utf-8 -*-
"""回归锁：拦截模型失败占位符污染、旧图串线、转发伪造你好、单括号斗图泄露与私人空间好奇。"""
import asyncio
import gc
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import curiosity
import qq_openclaw_bridge as b
import sticker_store as ss
import vision_notes as vn


class HallucinationAndAttributionFixesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hallu_fix_")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(gc.collect)
        self.env = patch.dict(
            os.environ,
            {
                "DATA_DIR": self.tmp.name,
                "PERSONA_DATA_DIR": str(Path(self.tmp.name) / "persona"),
                "QQ_DRY_RUN": "1",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        vn._reset_cache()
        curiosity._reset_cache()

    def test_sticker_store_rejects_poisoned_model_failure_and_template_meanings(self):
        self.assertEqual("", ss._to_mood("（模型未返回有效"))
        self.assertEqual("", ss._to_mood("发图人的情绪，一两个词"))
        idx_dir = Path(self.tmp.name) / "stickers"
        idx_dir.mkdir(parents=True, exist_ok=True)
        (idx_dir / "index.json").write_text(
            json.dumps(
                {
                    "99ecc121f9fe": {
                        "id": "99ecc121f9fe",
                        "hash": "abc123",
                        "src": "https://example.com/a.jpg",
                        "meaning": "（模型未返回有效",
                        "meaning_src": "vision",
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.assertEqual({}, ss.meaning_for_id("99ecc121f9fe"))
        self.assertEqual({}, ss.meaning_for_sha("abc123"))
        self.assertEqual({}, ss.meaning_for_src("https://example.com/a.jpg"))
        self.assertFalse(ss.set_meaning("99ecc121f9fe", "（模型未返回有效", source="vision"))
        self.assertFalse(vn.meaning_like("（模型未返回有效"))

    def test_vision_notes_rejects_prompt_template_echo(self):
        template_echo = json.dumps(
            {
                "kind": "表情包/动画表情/照片/截图/插画/其他",
                "intent": "发图的人想表达什么、想要什么回应，一句话",
                "mood": "发图人的情绪，一两个词",
                "text_in_image": "图上的字，没有就空串",
                "objects": ["只有照片", "截图才列 2 到 5 个东西"],
            },
            ensure_ascii=False,
        )
        self.assertIsNone(vn.parse_note(template_echo))

    def test_image_denial_and_bare_placeholder_do_not_refer_to_old_image(self):
        self.assertFalse(b._refers_to_image("[图片]"))
        self.assertFalse(b._refers_to_image("我没有发照片呀"))
        self.assertFalse(b.image_reference_intent("[图片]"))
        self.assertFalse(b.image_reference_intent("我没有发照片呀"))
        self.assertTrue(b._refers_to_image("你看这张图"))
        self.assertTrue(b.image_reference_intent("这图是什么"))

    def test_forward_message_never_fabricates_hello_in_group_or_private(self):
        ev_forward = {"message": [{"type": "forward", "data": {"id": "123"}}], "raw_message": ""}
        _at, txt, imgs, _v = b.parse_message(ev_forward)
        self.assertEqual("[聊天记录]", txt)
        self.assertEqual([], imgs)

        calls = []

        async def _check():
            with patch.object(b, "ask_openclaw", side_effect=lambda *a, **k: calls.append(a)):
                await b.handle_group_message(
                    None,
                    {
                        "self_id": "999",
                        "user_id": "1001",
                        "group_id": "771177",
                        "message_id": 501,
                        "message": [{"type": "forward", "data": {"id": "123"}}],
                        "raw_message": "",
                        "sender": {"nickname": "莫若语"},
                    },
                )
                await b._handle_private_message(
                    None,
                    {
                        "self_id": "999",
                        "user_id": "1001",
                        "message_id": 502,
                        "message": [{"type": "forward", "data": {"id": "123"}}],
                        "raw_message": "",
                        "_observations_recorded": True,
                    },
                )

        asyncio.run(_check())
        self.assertEqual([], calls)
        cached = list(b.group_message_cache.get("771177") or [])
        self.assertTrue(cached and cached[-1]["text"] == "[聊天记录]")

    def test_curiosity_rejects_private_qq_zone_topics(self):
        self.assertIsNone(curiosity.note_mention("阿衍空间里具体写了什么内容"))
        self.assertIsNone(curiosity.record_deferred("QQ空间里写了啥"))
        self.assertEqual([], curiosity.all_topics())


if __name__ == "__main__":
    unittest.main()
