"""Regression coverage for local tools, group routing and mixed media."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))

import conversation_plan
import local_attachments
import local_divination
import local_weather
import onebot_transport
import qq_openclaw_bridge as bridge
import reply_delivery
import toolkit


class LocalTurns(unittest.IsolatedAsyncioTestCase):
    async def test_direct_tarot_delivers_unchanged_cards_without_generation(self):
        key = "private-user-9000000001"
        self.addCleanup(bridge.histories.pop, key, None)
        self.addCleanup(bridge._PENDING_DELIVERIES.pop, key, None)
        cards = "抽到了这组牌。\n【当前建议】愚者 · 正位：新的开始。"
        draw = AsyncMock(return_value={"ok": True, "text": cards})
        with patch.object(toolkit, "run_agent_tool", draw), \
             patch.object(bridge, "call_openclaw", AsyncMock()) as text, \
             patch.object(bridge, "save_histories"):
            self.assertEqual(cards, await bridge.ask_openclaw(key, "塔罗抽一张", speaker_id="9000000001"))
        self.assertEqual(draw.await_args.args[0], "tarot")
        self.assertEqual(draw.await_args.kwargs["visibility"], "private")
        text.assert_not_awaited()

    async def test_direct_weather_uses_verified_day_without_fabricating_rain(self):
        payload = {"current_condition": [{"temp_C": "20"}], "weather": [
            {"mintempC": "15", "maxtempC": "21", "hourly": [{"chanceofrain": "40"}]},
            {"mintempC": "12", "maxtempC": "15"},
        ]}
        data = local_weather.parse("测试市", "wttr.in", payload)
        with patch.dict(local_weather._cache, clear=True), \
             patch.object(local_weather, "_fetch", AsyncMock(return_value=data)) as fetch:
            a, b = await asyncio.gather(local_weather.get("测试市"), local_weather.get("测试市"))
            self.assertEqual(a, b)
            fetch.assert_awaited_once()
        self.assertIn("明天 12–15℃", local_weather.render("测试市", data, "明天天气"))
        self.assertNotIn("降雨概率", local_weather.render("测试市", data, "明天天气"))
        self.assertIn("40%", local_weather.render("测试市", data, "今天会下雨吗"))
        self.assertIn("只能查到", local_weather.render("测试市", data, "大后天天气怎么样"))

    async def test_table_and_video_use_local_or_direct_routes(self):
        address = "https://multimedia.nt.qq.com.cn/download"
        with patch.object(local_attachments, "table", AsyncMock(return_value={"ok": True, "text": "合计 12"})) as table, \
             patch.object(local_attachments, "video", AsyncMock(return_value={"ok": True, "text": "观察摘要"})) as video, \
             patch.object(toolkit, "log_call"), patch.object(toolkit, "_record_tool_execution", return_value="success"):
            await toolkit.run_agent_tool("excel", "统计\n文件地址：" + address)
            await toolkit.run_agent_tool("video", address)
            table.assert_awaited_once_with(address)
            video.assert_awaited_once_with(address)
            with patch.dict(toolkit.os.environ, {"TOOL_AGENT_FALLBACK": "0"}):
                self.assertFalse((await toolkit.run_agent_tool("video2", address))["ok"])

    async def test_sticker_hit_removes_its_pixels_without_waiting_for_note(self):
        def lookup(url):
            return {"meaning": "安慰一下", "src": "human"} if url == "known.gif" else {}

        with patch("sticker_store.meaning_for_src", side_effect=lookup), \
             patch.object(bridge, "_note_ready", AsyncMock(return_value={"kind": "照片"})) as ready:
            urls, cards = await bridge._image_reply_material("[图片]", ["known.gif", "photo.jpg"])
        self.assertEqual(["photo.jpg"], urls)
        self.assertIn("安慰一下", cards)
        self.assertEqual(ready.await_args.args[0], "photo.jpg")


class LocalAlgorithms(unittest.TestCase):
    def test_napcat_reaction_is_preserved_as_a_sticker(self):
        import vision_notes
        event = {"message": [{"type": "image", "data": {"file": "reaction.gif", "sub_type": 1}},
                             {"type": "image", "data": {"file": "photo.jpg", "sub_type": 0}}]}
        _, text, media, _ = bridge.parse_message(event)
        self.assertEqual(text, "[表情][图片]")
        self.assertIsInstance(media[0], vision_notes.StickerRef)
        self.assertNotIsInstance(media[1], vision_notes.StickerRef)

    def test_tool_log_keeps_concurrent_results_and_recovers_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tool_calls.json"
            path.write_bytes(b'broken prior log')
            with patch.object(toolkit, "TOOL_LOG_FILE", path):
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(lambda n: toolkit.log_call(str(n), True), range(12)))
                self.assertEqual({str(n) for n in range(12)}, {row["tool"] for row in toolkit.recent_calls()})
            self.assertEqual(b'broken prior log', path.with_suffix(".json.corrupt").read_bytes())

    def test_cq_string_preserves_mentions_replies_and_escaped_text(self):
        raw = "甲&#91;乙&#93;[CQ:at,qq=9000000002][CQ:reply,id=17]后文&amp;"
        event = {"self_id": "9000000002", "message": raw}
        segments = onebot_transport.message_segments(event)
        self.assertEqual(["text", "at", "reply", "text"], [row["type"] for row in segments])
        self.assertEqual((True, "甲[乙]后文&", []), bridge.parse_message(event)[:3])
        self.assertEqual(17, bridge.extract_quoted_message_id(event))

    def test_group_candidate_stops_at_a_previous_recipient(self):
        context = [
            {"user_id": "10", "group_id": "30", "ts": 91, "text": "问阿乙", "at_targets": ["11"], "seq": 1},
            {"user_id": "10", "group_id": "30", "ts": 95, "text": "问你", "at_targets": ["12"], "seq": 2},
        ]
        got = conversation_plan.group_candidate(context, "12", now=100)
        self.assertTrue(got["allowed"])
        self.assertEqual("问你", got["text"])

    def test_hexagrams_cover_all_trigram_pairs(self):
        trigrams = set(local_divination.TRIGRAM.values())
        self.assertEqual({(a, b) for a in trigrams for b in trigrams}, set(local_divination.HEX64))

    def test_spreadsheet_statistics_keep_column_gaps(self):
        archive = io.BytesIO()
        sheet = '<worksheet><sheetData><row><c r="B1"><v>3</v></c></row>' \
                '<row><c r="B2"><v>9</v></c></row></sheetData></worksheet>'
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("xl/worksheets/sheet1.xml", sheet)
        self.assertIn("第 2 列：2 个数值，合计 12", local_attachments.inspect_table(archive.getvalue()))
        self.assertIn("合计 12", local_attachments.inspect_table(b"name,value\na,3\nb,9\n"))
        self.assertFalse(local_attachments.allowed_url("https://multimedia.nt.qq.com.cn@example.com/x"))

    def test_long_message_splits_without_losing_content(self):
        text = "甲" * 20 + "。\n\n" + "乙" * 24
        parts = reply_delivery.split_qq_text(text, 25)
        self.assertEqual(text, "".join(parts))
        self.assertTrue(parts[0].endswith("\n\n"))
        self.assertTrue(all(len(part) <= 25 for part in parts))
