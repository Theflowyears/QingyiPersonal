"""Tests for independent Direct-Chat persistence, worker, and Web/PWA routes."""
import asyncio
import inspect
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
WEB = ROOT / "website"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))
if str(WEB) not in sys.path:
    sys.path.append(str(WEB))

import direct_chat as dc           # noqa: E402
import napcat_channel as nc        # noqa: E402
import qq_openclaw_bridge as bridge  # noqa: E402
import sticker_store as ss         # noqa: E402


class DirectChatCoreAndWorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dchat_core_")
        self._old = {k: os.environ.get(k) for k in ("DATA_DIR", "PERSONA_DATA_DIR", "QQ_DRY_RUN")}
        os.environ["DATA_DIR"] = self.dir
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.dir, "persona")
        os.environ["QQ_DRY_RUN"] = "1"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_enqueue_heartbeat_and_reply_lifecycle(self):
        import direct_chat as dc
        dc.touch_heartbeat(min_interval=0)
        snap0 = dc.snapshot()
        self.assertTrue(snap0["brain_online"])
        self.assertEqual(snap0["messages"], [])

        enq = dc.enqueue_user_message("在吗清漪")
        self.assertIsNotNone(enq)
        self.assertEqual(dc.snapshot()["pending"], 1)

        claimed = dc.take_pending(limit=2)
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["text"], "在吗清漪")
        self.assertTrue(dc.snapshot()["processing"])

        dc.complete_reply(
            claimed[0]["id"],
            ["在的，主人。", "这个通道断不了哦。"],
            stickers=["aaa111"],
            elapsed_ms=420,
            msg_id=claimed[0]["msg_id"],
        )
        snap1 = dc.snapshot()
        self.assertFalse(snap1["processing"])
        self.assertEqual(len(snap1["messages"]), 3)
        self.assertEqual(snap1["messages"][0]["status"], "done")
        self.assertEqual(snap1["messages"][-1]["stickers"], ["aaa111"])

        self.assertTrue(dc.clear_history())
        self.assertEqual(dc.snapshot()["messages"], [])

    async def test_committed_arrival_wakes_worker_before_poll_and_poll_recovers_without_notice(self):
        import direct_chat as dc
        from unittest.mock import patch

        ready = asyncio.Event()
        arrivals = asyncio.Queue()

        async def process():
            ready.set()
            for request in dc.take_pending():
                await arrivals.put(request["text"])

        address = str(Path(self.dir) / "worker-address.json")
        with patch.object(dc, "_wake_file", return_value=address):
            worker = asyncio.create_task(dc.run_worker(process, poll_interval=3.0))
            try:
                await asyncio.wait_for(ready.wait(), 1.0)
                await asyncio.to_thread(dc.enqueue_user_message, "第一条")
                self.assertEqual("第一条", await asyncio.wait_for(arrivals.get(), 1.0))
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

            ready.clear()
            with patch.object(dc, "_notify_worker"):
                worker = asyncio.create_task(dc.run_worker(process, poll_interval=0.05))
                try:
                    await asyncio.wait_for(ready.wait(), 1.0)
                    await asyncio.to_thread(dc.enqueue_user_message, "第二条")
                    self.assertEqual("第二条", await asyncio.wait_for(arrivals.get(), 1.0))
                finally:
                    worker.cancel()
                    await asyncio.gather(worker, return_exceptions=True)

    def test_a_failed_claim_leaves_the_request_pending(self):
        import direct_chat as dc
        from unittest.mock import patch

        dc.enqueue_user_message("等一下再拿")
        with patch.object(dc, "_save_unlocked", return_value=False):
            self.assertEqual([], dc.take_pending())
        self.assertEqual(1, dc.snapshot()["pending"])
        self.assertEqual("等一下再拿", dc.take_pending()[0]["text"])

    def test_dead_worker_reclaim_and_expired_or_superseded_write_are_fenced(self):
        import direct_chat as dc
        import time
        from unittest.mock import patch

        enqueued = dc.enqueue_user_message("光线像是转暗了。")
        msg_id = enqueued["message"]["id"]
        with patch.object(dc, "_process_identity", return_value="old"):
            primary = dc.take_pending()[0]
        self.assertTrue(dc.mark_recoverable(primary["id"], primary["claim"]))
        with patch.object(dc, "_process_identity", return_value="fresh"), \
                patch.object(dc.time, "time", return_value=time.time() + 4):
            retry = dc.take_pending()[0]
            self.assertTrue(retry["recovering"])
            self.assertNotEqual(primary["claim"], retry["claim"])
            self.assertEqual([], dc.complete_reply(primary["id"], ["旧进程的结果"], msg_id=msg_id,
                                                   claim=primary["claim"]))
            self.assertFalse(dc.defer_recovery(retry["id"], retry["claim"]))
            dc.enqueue_user_message("新话题。")
            self.assertEqual([], dc.complete_reply(retry["id"], ["迟到的正文"], msg_id=msg_id,
                                                   claim=retry["claim"]))
        self.assertEqual("superseded", dc.snapshot()["messages"][0]["status"])

    def test_delta_keeps_status_updates_and_resets_after_clear(self):
        import direct_chat as dc

        item = dc.enqueue_user_message("需要状态更新。")
        cursor = item["message"]["id"]
        first = dc.snapshot(delta=True)
        self.assertTrue(first["reset"])
        self.assertEqual(cursor, first["cursor"])
        req = dc.take_pending()[0]
        dc.complete_reply(req["id"], ["回来啦。", "已经处理好了。"], msg_id=cursor, claim=req["claim"])
        delta = dc.snapshot(after_id=cursor, delta=True)
        self.assertFalse(delta["reset"])
        self.assertEqual(2, len(delta["messages"]))
        self.assertEqual({"id": cursor, "status": "done", "elapsed_ms": 0}, delta["updates"][0])
        dc.clear_history()
        self.assertTrue(dc.snapshot(after_id=cursor, delta=True)["reset"])

    def test_reply_expires_visibly_when_worker_does_not_return(self):
        import direct_chat as dc
        import time
        from unittest.mock import patch

        item = dc.enqueue_user_message("已经超过补答窗口。")
        req = dc.take_pending()[0]
        self.assertTrue(dc.mark_recoverable(req["id"], req["claim"]))
        msg_id = item["message"]["id"]
        with patch.object(dc.time, "time", return_value=time.time() + 61):
            snap = dc.snapshot(after_id=msg_id, delta=True)
            self.assertEqual("expired", snap["updates"][0]["status"])
            self.assertFalse(snap["processing"])
            self.assertEqual([], dc.complete_reply(req["id"], ["过期的正文。"], msg_id=msg_id, claim=req["claim"]))

    def test_failed_reply_write_has_no_commit_and_long_text_is_preserved(self):
        import direct_chat as dc
        from unittest.mock import patch

        dc.enqueue_user_message("完整正文")
        request = dc.take_pending()[0]
        long_text = "甲" * 1500 + "结尾。"
        with patch.object(dc, "_save_unlocked", return_value=False):
            result = dc.complete_reply(request["id"], [long_text], msg_id=request["msg_id"])
        self.assertEqual([], result)
        self.assertEqual(1, dc.snapshot()["in_flight"])
        saved = dc.complete_reply(request["id"], [long_text], msg_id=request["msg_id"])
        self.assertEqual([1500, 3], [len(row["text"]) for row in saved])
        self.assertEqual(long_text, "".join(row["text"] for row in saved))
        self.assertEqual([(1, 2), (2, 2)], [(row["reply_part"], row["reply_parts"]) for row in saved])
        self.assertTrue(all(row["delivery_status"] == "committed" for row in saved))

    async def test_worker_runs_independently_of_onebot_and_strips_markers(self):
        import direct_chat as dc
        import napcat_channel as nc
        import qq_openclaw_bridge as bridge
        import sticker_store as ss

        # Ensure NapCat/OneBot WS is completely disconnected
        nc.channel.unbind()
        self.assertFalse(nc.channel.connected)

        enq = dc.enqueue_user_message("QQ 断了还能聊吗")
        orig_ask = bridge.ask_openclaw
        orig_pick = ss.pick_by_sid
        orig_masters = set(bridge.MASTER_QQ_IDS)
        seen_calls = []

        async def fake_ask(user_key, text, **kwargs):
            inspect.signature(orig_ask).bind(user_key, text, **kwargs)
            seen_calls.append((user_key, text, kwargs))
            self.assertEqual("", kwargs.get("context_note"))
            bridge.STICKER_WISH[user_key] = "sid999"
            bridge._PENDING_DELIVERIES[user_key] = {"text": "当然可以呀。"}
            return "当然可以呀。[斗图:sid999] 我一直在。"

        bridge.MASTER_QQ_IDS = {"1000000001"}
        bridge.ask_openclaw = fake_ask
        ss.pick_by_sid = lambda sid: {"id": "sid999", "abs": "/tmp/fake.png"} if sid == "sid999" else None
        try:
            await bridge.process_direct_chat_requests()
        finally:
            bridge.MASTER_QQ_IDS = orig_masters
            bridge.ask_openclaw = orig_ask
            ss.pick_by_sid = orig_pick

        self.assertEqual(len(seen_calls), 1)
        uk, _, kw = seen_calls[0]
        self.assertEqual(uk, "private-user-1000000001")
        self.assertEqual(kw.get("speaker_id"), "1000000001")
        self.assertEqual(kw.get("speaker_nick"), bridge.MASTER_DISPLAY_NAME)
        self.assertNotIn("images", kw)
        self.assertIn("image_urls", kw)
        self.assertNotIn(uk, bridge.STICKER_WISH)
        self.assertNotIn(uk, bridge._PENDING_DELIVERIES)

        snap = dc.snapshot()
        assistants = [m for m in snap["messages"] if m["role"] == "assistant"]
        self.assertTrue(assistants)
        joined = "".join(m["text"] for m in assistants)
        self.assertIn("当然可以呀", joined)
        self.assertNotIn("斗图", joined)
        self.assertEqual(assistants[-1]["stickers"], ["sid999"])

    async def test_home_weather_uses_cached_ambient_without_wait_or_tool(self):
        import datetime as _dt
        import time as _t
        from unittest.mock import AsyncMock, patch
        import direct_chat as dc
        import life_line as ll

        today = ll._day_key(_dt.datetime.now(ll._tz()))
        ll.save_ambient({
            "day": today,
            "city": "香港",
            "weather": {
                "city": "香港",
                "now_temp": 21,
                "humidity": 71,
                "forecast": "今晚多云，明早约19度",
                "warnings": [],
                "summary": "香港现在约 21°C，湿度约 71%，今晚多云，明早约19度",
            },
            "weather_ts": _t.time(),
            "local_events": ["港岛傍晚微风清爽"],
            "local_ts": _t.time(),
        })
        self.assertEqual(bridge._pick_city("吃啦，今天你那天气怎么样"), "香港")

        dc.enqueue_user_message("今天你那天气怎么样呀")

        orig_masters = set(bridge.MASTER_QQ_IDS)
        bridge.MASTER_QQ_IDS = {"1000000001"}
        bridge.histories.pop("private-user-1000000001", None)
        try:
            with patch.dict(os.environ, {"MASTER_WEATHER_CITY": ""}), \
                    patch.object(bridge, "call_openclaw", new=AsyncMock()) as model, \
                    patch.object(bridge, "_fetch_weather", new=AsyncMock()) as fw, \
                    patch.object(bridge, "_begin_lookup") as bl:
                await bridge.process_direct_chat_requests()
        finally:
            bridge.MASTER_QQ_IDS = orig_masters

        fw.assert_not_awaited()
        bl.assert_not_called()
        model.assert_not_awaited()
        snap = dc.snapshot()
        assistants = [m for m in snap["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistants), 1)
        self.assertTrue(assistants[0]["text"].startswith("我这边（香港）"))
        self.assertIn("21℃", assistants[0]["text"])
        self.assertNotIn("稍等", assistants[0]["text"])

    async def test_pwa_weather_delivers_home_before_verified_owner_reminder(self):
        import direct_chat as dc
        import life_line
        from unittest.mock import AsyncMock, patch

        dc.enqueue_user_message("今天你那天气怎么样呀")
        home = {"city": "香港", "now_temp": 22, "desc": "多云"}
        other = {"city": "厦门", "now_temp": 10, "feels": 8}
        bridge.histories.pop("private-user-1000000001", None)
        with patch.dict(os.environ, {"MASTER_WEATHER_CITY": "厦门"}), \
             patch.object(bridge, "MASTER_QQ_IDS", {"1000000001"}), \
             patch.object(life_line, "get_ambient_weather", return_value=home), \
             patch.object(bridge, "_fetch_weather", new=AsyncMock(return_value=other)) as fetch, \
             patch.object(bridge, "call_openclaw", new=AsyncMock()) as model:
            await bridge.process_direct_chat_requests()
        fetch.assert_awaited_once_with("厦门", session="private-user-1000000001", visibility="private")
        model.assert_not_awaited()
        replies = [m["text"] for m in dc.snapshot()["messages"] if m["role"] == "assistant"]
        self.assertTrue(replies[0].startswith("我这边（香港），现在 22℃"), replies)
        comparison = "".join(replies)
        self.assertLess(comparison.index("22℃"), comparison.index("10℃"))
        self.assertIn("你那边（厦门）", comparison)
        self.assertIn("穿暖一点", comparison)

    async def test_home_nearby_events_answer_without_web_search(self):
        import datetime as _dt
        import time as _t
        from unittest.mock import patch
        import direct_chat as dc
        import life_line as ll

        today = ll._day_key(_dt.datetime.now(ll._tz()))
        ll.save_ambient({
            "day": today,
            "city": "香港",
            "weather": {"city": "香港", "summary": "香港现在约 22°C"},
            "weather_ts": _t.time(),
            "local_events": ["傍晚维港附近微风干燥"],
            "local_ts": _t.time(),
        })
        dc.enqueue_user_message("你家附近今天有什么事吗")
        seen_prompts = []

        async def fake_model(msgs, **kw):
            seen_prompts.append("\n".join(str(m.get("content") or "") for m in msgs if isinstance(m, dict)))
            return "楼下风不大，傍晚这边维港微风干燥挺舒服的。"

        orig_masters = set(bridge.MASTER_QQ_IDS)
        bridge.MASTER_QQ_IDS = {"1000000001"}
        bridge.histories.pop("private-user-1000000001", None)
        try:
            with patch.object(bridge, "call_openclaw", side_effect=fake_model), \
                    patch.object(bridge, "_begin_lookup") as bl:
                await bridge.process_direct_chat_requests()
        finally:
            bridge.MASTER_QQ_IDS = orig_masters

        bl.assert_not_called()
        self.assertIn("傍晚维港附近微风干燥", seen_prompts[0])

    async def test_direct_chat_lookup_follow_up_delivers_when_onebot_offline(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        import direct_chat as dc
        import napcat_channel as nc

        nc.channel.unbind()
        bridge._BRIDGE_WS["ws"] = None
        bridge._OWED_DELIVERED.clear()
        bridge.histories.pop("private-user-1000000001", None)

        dc.enqueue_user_message("宝宝今天厦门天气如何")
        orig_masters = set(bridge.MASTER_QQ_IDS)
        bridge.MASTER_QQ_IDS = {"1000000001"}
        try:
            with patch.object(
                bridge, "_fetch_weather",
                new=AsyncMock(return_value={
                    "city": "厦门", "now_temp": "23", "feels": "23",
                    "desc": "晴", "today_min": "18", "today_max": "25",
                    "rain_chance": 0, "source": "wttr.in",
                }),
            ), patch.object(
                bridge, "call_openclaw",
                new=AsyncMock(return_value="厦门今天晴，现在23度，最高25度。"),
            ):
                await bridge.process_direct_chat_requests()
                for _ in range(40):
                    await asyncio.sleep(0.05)
                    assistants = [m for m in dc.snapshot()["messages"] if m["role"] == "assistant"]
                    if any("23℃" in m["text"] for m in assistants):
                        break
        finally:
            bridge.MASTER_QQ_IDS = orig_masters

        assistants = [m for m in dc.snapshot()["messages"] if m["role"] == "assistant"]
        self.assertGreaterEqual(len(assistants), 2)
        self.assertTrue(any("23℃" in m["text"] and "厦门" in m["text"] for m in assistants), assistants)


class DirectChatWebRoutesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dchat_web_")
        self._old = os.environ.get("DATA_DIR")
        os.environ["DATA_DIR"] = self.dir
        if str(WEB) not in sys.path:
            sys.path.append(str(WEB))
        if str(BOT) not in sys.path:
            sys.path.insert(0, str(BOT))
        from flask import Flask
        import ceylan_dashboard
        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test-secret"
        ceylan_dashboard.install(app, {})
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        if self._old is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_chat_pwa_and_auth_routes(self):
        # Unauthenticated redirects to login with ?next=/admin/chat
        r = self.client.get("/admin/chat")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/admin/login", r.headers["Location"])

        # PWA manifest & Service Worker endpoints
        mr = self.client.get("/admin/manifest.webmanifest")
        self.assertEqual(mr.status_code, 200)
        manifest = json.loads(mr.get_data(as_text=True))
        self.assertEqual(manifest["start_url"], "/admin/chat")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual({icon["sizes"] for icon in manifest["icons"]}, {"192x192", "512x512"})
        for icon in manifest["icons"]:
            asset = self.client.get(icon["src"])
            self.assertEqual(asset.mimetype, "image/png")
            asset.close()

        sw = self.client.get("/admin/sw.js")
        self.assertEqual(sw.status_code, 200)
        self.assertEqual(sw.headers.get("Service-Worker-Allowed"), "/admin/")

        # Authenticated admin session
        with self.client.session_transaction() as s:
            s["ceylan_admin"] = True
            s["ceylan_role"] = "admin"

        page = self.client.get("/admin/chat")
        self.assertEqual(page.status_code, 200)
        self.assertIn("直连私聊", page.get_data(as_text=True))
        self.assertIn('data-read-only="false"', page.get_data(as_text=True))
        self.assertIn("no-store", page.headers["Cache-Control"])

        tr = self.client.get("/admin/api/bot/transport/status")
        self.assertEqual(tr.status_code, 200)
        self.assertIn("direct_chat", tr.get_json()["data"])

        send_r = self.client.post("/admin/api/direct-chat/send", json={"text": "你好清漪"})
        self.assertEqual(send_r.status_code, 200)
        self.assertEqual(send_r.get_json()["message"]["text"], "你好清漪")

        hist_r = self.client.get("/admin/api/direct-chat/history")
        self.assertEqual(hist_r.status_code, 200)
        self.assertIn("no-store", hist_r.headers["Cache-Control"])
        self.assertEqual(len(hist_r.get_json()["messages"]), 1)

        clr_r = self.client.post("/admin/api/direct-chat/clear", json={})
        self.assertEqual(clr_r.status_code, 200)
        self.assertEqual(self.client.get("/admin/api/direct-chat/history").get_json()["messages"], [])

    def test_post_reports_queue_write_failure(self):
        import direct_chat as dc
        from unittest.mock import patch

        with self.client.session_transaction() as session:
            session["ceylan_admin"] = True
            session["ceylan_role"] = "admin"
        with patch.object(dc, "_save_unlocked", return_value=False), patch.object(dc, "_notify_worker") as wake:
            response = self.client.post("/admin/api/direct-chat/send", json={"text": "试一条"})
        self.assertEqual(503, response.status_code)
        self.assertEqual(0, dc.snapshot()["pending"])
        wake.assert_not_called()

    def test_observer_cannot_send_or_clear_direct_chat(self):
        with self.client.session_transaction() as s:
            s["ceylan_admin"] = True
            s["ceylan_role"] = "observer"
        page = self.client.get("/admin/chat")
        self.assertIn('data-read-only="true"', page.get_data(as_text=True))
        self.assertEqual(self.client.get("/admin/api/direct-chat/history").status_code, 200)
        self.assertEqual(self.client.post("/admin/api/direct-chat/send", json={"text": "x"}).status_code, 403)
        self.assertEqual(self.client.post("/admin/api/direct-chat/clear", json={}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
