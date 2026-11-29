"""Regressions for the V4 chat, console queue and scoped video path."""

import asyncio
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

BOT = Path(__file__).resolve().parents[1] / "bot"
sys.path.insert(0, str(BOT))

import bili
import history_log
import qq_openclaw_bridge as bridge
import reply_policy
import reply_postprocess
import whisper


class IsolatedData(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, DATA_DIR=folder.name))


class WhisperQueue(IsolatedData):
    def test_web_and_worker_writes_are_atomic_across_processes(self):
        command = (
            "import sys;sys.path.insert(0,sys.argv[1]);import whisper;"
            "[whisper.queue_request('chat', sys.argv[2]+str(i)) for i in range(12)]"
        )
        with subprocess.Popen([sys.executable, "-B", "-c", command, str(BOT), "web-"]) as web:
            for i in range(12):
                whisper.queue_request("chat", "bot-" + str(i))
            self.assertEqual(0, web.wait(timeout=20))
        data = whisper.snapshot()
        self.assertEqual(24, data["pending"])
        self.assertEqual(set(row["text"] for row in data["chat"]),
                         set(row["text"] for row in whisper.pending_requests(24)))

    def test_request_survives_failed_write_and_reply_is_idempotent(self):
        key = whisper.queue_request("chat", "回来接着说")
        with patch("safe_store.atomic_write_json", return_value=False):
            with self.assertRaises(OSError):
                whisper.finish_request(key, "在呢，接着说。")
        self.assertEqual([key], [row["id"] for row in whisper.pending_requests()])
        self.assertEqual("replied", whisper.finish_request(key, "在呢，接着说。"))
        self.assertEqual("missing", whisper.finish_request(key, "不能重复追加。"))
        self.assertEqual(["回来接着说", "在呢，接着说。"],
                         [row["text"] for row in whisper.snapshot()["chat"]])

    async def test_wish_context_is_bound_and_failed_attempt_does_not_drop_followups(self):
        actual = whisper.add_wish("一起看那场比赛")
        self.assertIsNone(whisper.queue_request("wish", "这条不要入队", "missing"))
        key = whisper.queue_request("wish", "周日吧", actual["id"])
        whisper.queue_request("chat", "我还想问另一件事")
        with patch.object(bridge, "ask_openclaw", AsyncMock(side_effect=TimeoutError)) as call:
            await bridge.process_whisper_requests()
        self.assertEqual("wish-" + actual["id"], call.await_args.args[0])
        self.assertIn(actual["text"], call.await_args.kwargs["context_note"])
        self.assertEqual([], whisper.pending_requests())
        self.assertEqual(2, whisper.snapshot()["pending"])
        with patch.object(whisper.time, "time", return_value=time.time() + 10):
            self.assertEqual(key, whisper.pending_requests()[0]["id"])

    async def test_console_waiting_line_never_calls_qq(self):
        with patch.dict(bridge._BRIDGE_WS, ws=object()), \
             patch.object(bridge, "QQ_DRY_RUN", False), \
             patch.object(bridge, "send_private_msg", AsyncMock()) as send:
            self.assertFalse(await bridge._hold_bubble(None, "900000", ("稍等",), "whisper"))
            send.assert_not_awaited()


class ReplyDeadline(IsolatedData):
    async def test_deadline_drops_repeated_transcript_without_calling_model(self):
        line = "那个帐号今天是不是又说错话了？"
        call = AsyncMock()
        answer, trace = await reply_postprocess.run(line, {
            "text": line, "directed": True, "call_model": call,
            "rewrite_deadline": time.monotonic() - 1,
        })
        self.assertEqual(reply_policy.DIRECT_UNANSWERED, answer)
        self.assertEqual(0, trace["llm_rewrites"])
        call.assert_not_awaited()

    async def test_wrong_speaker_is_removed_when_rewrite_budget_is_zero(self):
        call = AsyncMock()
        with patch("claim_check.cross_check", return_value={"issues": ["speaker_swap"], "text": ""}):
            answer, trace = await reply_postprocess.run("确定是你说的。", {
                "text": "谁说的？", "dialogue_state": {"turns": []},
                "directed": True, "call_model": call, "max_llm_rewrites": 0,
            })
        self.assertEqual(reply_policy.DIRECT_UNANSWERED, answer)
        self.assertEqual(0, trace["llm_rewrites"])
        call.assert_not_awaited()


class ConversationHistoryIndex(IsolatedData):
    def test_append_updates_warm_index_and_reads_external_appends(self):
        history_log.append("a", "user", "第一句", ts=100)
        self.assertEqual(100, history_log.last_ts("a"))
        with patch.object(history_log, "_lines", wraps=history_log._lines) as scan:
            history_log.append("b", "user", "另一段的消息", ts=150)
            history_log.append("a", "assistant", "接着聊", ts=110)
            self.assertEqual(110, history_log.last_ts("a"))
            self.assertEqual("接着聊", history_log.tail("a", 1)[0]["content"])
            scan.assert_not_called()
            with open(history_log._path(), "a", encoding="utf-8") as file:
                file.write('{"key":"a","role":"user","content":"external","ts":200}\n')
            self.assertEqual(200, history_log.last_ts("a"))
            self.assertEqual("external", history_log.tail("a", 1)[0]["content"])
            scan.assert_called_once()


class VideoScope(IsolatedData):
    async def test_video_notes_and_deduplication_are_bound_to_the_origin(self):
        video = {"ok": True, "bvid": "BV1V4fixture", "title": "单测标题"}
        session_a, session_b = "private-user-31", "private-user-32"
        subtitle_started, comments_started = asyncio.Event(), asyncio.Event()

        async def subtitles(_meta):
            subtitle_started.set()
            await asyncio.wait_for(comments_started.wait(), 1)
            return {"ok": True, "text": "样本字幕"}

        async def comments(_aid):
            comments_started.set()
            await asyncio.wait_for(subtitle_started.wait(), 1)
            raise OSError("unavailable")

        with patch.object(bridge, "_BILI_QUEUE", []), \
             patch.object(bili, "fetch_meta", AsyncMock(return_value=video)), \
             patch.object(bili, "fetch_subtitles", subtitles), \
             patch.object(bili, "fetch_comments", comments), \
             patch.object(bridge, "_bili_reaction", AsyncMock(return_value="一句视频感想")), \
             patch.object(bridge, "_kb_judge", AsyncMock()) as judge, \
             patch.dict(os.environ, BILI_VISION_ENABLED="0", BILI_MAX_PER_ROUND="2"):
            self.assertTrue(bridge._bili_queue_push("bvid", video["bvid"], "private", session_a))
            self.assertFalse(bridge._bili_queue_push("bvid", video["bvid"], "private", session_a))
            self.assertTrue(bridge._bili_queue_push("bvid", video["bvid"], "private", session_b))
            self.assertEqual(2, await bridge._bili_drain(bili))
            judge.assert_not_awaited()
        notes = bili.latest_notes()
        self.assertEqual({session_a, session_b}, {note["session"] for note in notes})
        self.assertTrue(all(note["has_subtitle"] for note in notes))
        self.assertNotEqual(notes[0]["event_id"], notes[1]["event_id"])
        self.assertEqual(notes[0], bili.note_for(video["bvid"], event_id=notes[0]["event_id"]))


if __name__ == "__main__":
    unittest.main()
