"""Tests for Plan 1 (multi-backend OneBot media & capability negotiation) and Plan 3 (Direct Chat PWA voice)."""
import asyncio
import base64
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import wave
import zlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
WEB = ROOT / "website"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))
if str(WEB) not in sys.path:
    sys.path.append(str(WEB))

import asr                      # noqa: E402
import direct_chat as dc        # noqa: E402
import direct_chat_handler as dch  # noqa: E402
import media_upload as mu       # noqa: E402
import napcat_channel as nc     # noqa: E402
import onebot_transport as obt  # noqa: E402
import qq_openclaw_bridge as bridge  # noqa: E402


def _make_wav_bytes(sample_rate=16000, frames=320):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"\x01\x00" * frames)
    return buf.getvalue()


def _make_png_bytes():
    # Minimal valid PNG header + IHDR chunk (>= 96 bytes after base64 encode)
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (b"\x00" * 100)


class OneBotTransportAndMediaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ob_media_")
        self._old_env = {
            k: os.environ.get(k)
            for k in ("DATA_DIR", "PERSONA_DATA_DIR", "ONEBOT_MEDIA_ROOT_MAP", "ASR_API_KEY", "ASR_ENABLED")
        }
        os.environ["DATA_DIR"] = self.dir
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.dir, "persona")
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)
        nc.channel.unbind()

    def tearDown(self):
        nc.channel.unbind()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_parse_and_remap_media_root_map(self):
        pairs = obt.parse_media_root_map("/app=/local/app;/app/.config/QQ=/local/qq_cfg")
        self.assertEqual(pairs[0][0], "/app/.config/QQ")
        mapped = obt.remap_media_path("/app/.config/QQ/nt_qq/pic/a.png", pairs)
        self.assertEqual(mapped, os.path.normpath("/local/qq_cfg/nt_qq/pic/a.png"))

        local_file = os.path.join(self.dir, "hello.wav")
        Path(local_file).write_bytes(b"RIFF0000WAVE")
        uri = Path(local_file).as_uri()
        self.assertEqual(os.path.normcase(obt.remap_media_path(uri, [])), os.path.normcase(local_file))

    def test_probe_onebot_ws_includes_version_fields(self):
        async def fake_call(ws, action, timeout=5.0, echo_prefix="probe"):
            if action == "get_login_info":
                return {"status": "ok", "retcode": 0, "data": {"user_id": 12345, "nickname": "TestBot"}}
            if action == "get_status":
                return {"status": "ok", "data": {"good": True, "online": True}}
            if action == "get_version_info":
                return {"status": "ok", "data": {"app_name": "Lagrange.OneBot", "app_version": "0.1.0", "protocol_version": "v11"}}
            return {"status": "failed"}

        class _WSCTX:
            async def __aenter__(self):
                return object()
            async def __aexit__(self, *args):
                return False

        import websockets
        with patch.object(websockets, "connect", return_value=_WSCTX()), \
             patch.object(obt, "_onebot_call_over_ws", side_effect=fake_call):
            res = obt.probe_onebot_ws("ws://127.0.0.1:3001", timeout=2.0)
        self.assertTrue(res["online"])
        self.assertEqual(res["app_name"], "Lagrange.OneBot")
        self.assertEqual(res["app_version"], "0.1.0")
        self.assertEqual(res["protocol_version"], "v11")

        # Error path still includes blank version fields
        with patch.object(websockets, "connect", side_effect=OSError("refused")):
            err = obt.probe_onebot_ws("ws://127.0.0.1:3001", timeout=1.0)
        self.assertFalse(err["online"])
        self.assertEqual(err["app_name"], "")
        self.assertEqual(err["protocol_version"], "")

    async def test_channel_capability_probing_and_unsupported_caching(self):
        sent = []

        class _WS:
            async def send(self, raw):
                pkt = json.loads(raw)
                sent.append(pkt["action"])
                echo = pkt["echo"]
                act = pkt["action"]
                if act == "get_version_info":
                    ch.feed({"echo": echo, "status": "ok", "retcode": 0, "data": {"app_name": "LLOneBot", "app_version": "3.0", "protocol_version": "11"}})
                elif act == "can_send_image":
                    ch.feed({"echo": echo, "status": "ok", "retcode": 0, "data": {"yes": True}})
                elif act == "can_send_record":
                    ch.feed({"echo": echo, "status": "ok", "retcode": 0, "data": {"yes": False}})
                elif act == "set_msg_emoji_like":
                    ch.feed({"echo": echo, "status": "failed", "retcode": 1404, "wording": "API not found"})
                elif act == "get_image":
                    ch.feed({"echo": echo, "status": "failed", "retcode": 1404, "wording": "temporary"})

        ch = nc.OneBotChannel()
        ch.bind(_WS(), backend_name="CustomOB")
        caps = await ch.probe_capabilities(timeout=2.0)
        self.assertEqual(caps["version_info"]["app_name"], "LLOneBot")
        self.assertTrue(ch.capabilities["can_send_image"])
        self.assertFalse(ch.capabilities["can_send_record"])

        # Optional 1404 action gets cached and won't hit WS a second time
        await ch.call("set_msg_emoji_like", {"message_id": 1}, timeout=1.0)
        self.assertFalse(ch.is_supported("set_msg_emoji_like"))
        count_before = len(sent)
        self.assertIsNone(await ch.call("set_msg_emoji_like", {"message_id": 1}, timeout=1.0))
        self.assertEqual(len(sent), count_before)

        # Core action is never suppressed
        await ch.call("get_image", {"file": "abc.png"}, timeout=1.0)
        self.assertTrue(ch.is_supported("get_image"))

    async def test_fetch_image_supports_base64_and_remapped_file_and_get_image(self):
        png_bytes = _make_png_bytes()
        b64 = base64.b64encode(png_bytes).decode("ascii")
        # 1. base64:// prefix
        out1 = await nc.fetch_image_as_dataurl("base64://" + b64, _allow_napcat=False)
        self.assertTrue(out1.startswith("data:image/png;base64,"))

        # 2. file:// + ONEBOT_MEDIA_ROOT_MAP
        host_dir = Path(self.dir) / "mapped_imgs"
        host_dir.mkdir(parents=True, exist_ok=True)
        local_png = host_dir / "pic.png"
        local_png.write_bytes(png_bytes)
        os.environ["ONEBOT_MEDIA_ROOT_MAP"] = f"/app/qq_cache={host_dir}"
        out2 = await nc.fetch_image_as_dataurl("/app/qq_cache/pic.png", _allow_napcat=False)
        self.assertTrue(out2.startswith("data:image/png;base64,"))

        # 3. get_image returning remote path remapped via ONEBOT_MEDIA_ROOT_MAP
        class _WS:
            async def send(self, raw):
                pkt = json.loads(raw)
                nc.channel.feed({
                    "echo": pkt["echo"],
                    "status": "ok",
                    "data": {"file": "/app/qq_cache/pic.png"},
                })

        nc.channel.bind(_WS())
        out3 = await nc.fetch_image_as_dataurl("remote-token.jpg")
        self.assertTrue(out3.startswith("data:image/png;base64,"))

    async def test_fetch_record_negotiation_and_cleanup(self):
        wav_bytes = _make_wav_bytes()
        wav_b64 = base64.b64encode(wav_bytes).decode("ascii")
        calls = []

        class _WS:
            async def send(self, raw):
                pkt = json.loads(raw)
                calls.append(pkt["params"])
                # Fail wav first to test fallback to mp3/raw returning base64
                if pkt["params"].get("out_format") == "wav":
                    nc.channel.feed({"echo": pkt["echo"], "status": "failed", "retcode": 1400})
                else:
                    nc.channel.feed({"echo": pkt["echo"], "status": "ok", "data": {"base64": wav_b64}})

        nc.channel.bind(_WS())
        rec_path, is_tmp = await nc.fetch_record_file({"file": "abc.silk"}, timeout=2.0)
        self.assertTrue(is_tmp)
        self.assertTrue(os.path.isfile(rec_path))
        self.assertEqual(calls[0].get("out_format"), "wav")
        self.assertEqual(calls[1].get("out_format"), "mp3")
        os.remove(rec_path)

        # Bridge transcribe_voice_segments unlinks temporary file returned by fetch_record_file
        tmp_path, is_tmp2 = await nc.fetch_record_file({"file": "abc.silk"}, timeout=2.0)
        self.assertTrue(os.path.isfile(tmp_path))
        with patch.object(nc, "fetch_record_file", new=AsyncMock(return_value=(tmp_path, True))), \
             patch.object(asr, "configured", return_value=True), \
             patch.object(asr, "transcribe_async", new=AsyncMock(return_value={"ok": True, "text": "测试语音内容"})):
            txt = await bridge.transcribe_voice_segments([{"file": "abc.silk"}], session="group:1", visibility="group")
        self.assertEqual(txt, "测试语音内容")
        self.assertFalse(os.path.exists(tmp_path))

    async def test_media_stream_budget_and_redirect_policy(self):
        import httpx
        import web_read

        urls = []
        reads = []

        class Chunks(httpx.AsyncByteStream):
            async def __aiter__(self):
                for count in range(4):
                    reads.append(count)
                    yield b"x" * 65536

        def handler(request):
            urls.append(request.url.host)
            if request.url.path == "/redirect":
                return httpx.Response(302, headers={"Location": "https://localhost/media"})
            return httpx.Response(200, stream=Chunks())

        factory = httpx.AsyncClient
        with patch.object(web_read, "_public_host", return_value=True), \
             patch.object(httpx, "AsyncClient", side_effect=lambda **opts: factory(
                 transport=httpx.MockTransport(handler), **opts)):
            self.assertEqual(await nc._download_media("https://fixture.example/large", 70000), b"")
            self.assertEqual(await nc._download_media("https://fixture.example/redirect", 70000), b"")
        self.assertEqual(reads, [0, 1])
        self.assertEqual(urls, ["fixture.example", "fixture.example"])

        # Gzip valid payload succeeds; gzip decompression bomb exceeds budget and aborts
        payload = b"hello-onebot-media-" * 20
        comp = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
        gz_ok = comp.compress(payload) + comp.flush()
        comp2 = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
        gz_bomb = comp2.compress(b"A" * 8192) + comp2.flush()

        class _BytesStream(httpx.AsyncByteStream):
            def __init__(self, raw):
                self._raw = raw
            async def __aiter__(self):
                yield self._raw

        def gz_handler(request):
            data = gz_ok if request.url.path == "/ok" else gz_bomb
            return httpx.Response(200, stream=_BytesStream(data), headers={"Content-Encoding": "gzip"})

        with patch.object(web_read, "_public_host", return_value=True), \
             patch.object(httpx, "AsyncClient", side_effect=lambda **opts: factory(
                 transport=httpx.MockTransport(gz_handler), **opts)):
            self.assertEqual(await nc._download_media("https://fixture.example/ok", 1024), payload)
            self.assertEqual(await nc._download_media("https://fixture.example/bomb", 1024), b"")

    async def test_native_mode_probes_and_failover_guards(self):
        from datetime import datetime, timezone
        import subprocess
        import login_probe as lp
        import watchdog as wd

        st_file = Path(self.dir) / "bot_status.json"
        now_iso = datetime.now(timezone.utc).isoformat()
        st_file.write_text(json.dumps({
            "received_at": now_iso,
            "online": True,
            "transport": {"mode": "native", "online": True, "desktop": {"ready": True}},
        }), encoding="utf-8")

        with patch.dict(os.environ, {
            "DATA_DIR": self.dir,
            "CEYLAN_BOT_STATUS_FILE": str(st_file),
            "ONEBOT_BACKEND_MODE": "native",
            "ONEBOT_BACKEND_NAME": "QQ 桌面通道",
        }):
            with patch.object(lp, "STATE", Path(self.dir) / "probe" / "state.json"), \
                 patch.object(lp, "EVENTS", Path(self.dir) / "probe" / "events.jsonl"), \
                 patch.object(lp, "_sh", side_effect=AssertionError("docker must not run in native mode")), \
                 patch.object(lp, "_onebot_login_info", side_effect=AssertionError("ws must not run in native mode")):
                res = lp.check()
                self.assertTrue(res["online"])
                self.assertEqual(res["container"], "native-desktop")
                self.assertTrue(res["desktop"]["ready"])

                # Stale heartbeat flips native probe offline cleanly
                st_file.write_text(json.dumps({
                    "received_at": "2020-01-01T00:00:00+00:00",
                    "online": True,
                    "transport": {"mode": "native", "online": True},
                }), encoding="utf-8")
                stale_res = lp.check()
                self.assertFalse(stale_res["online"])
                self.assertEqual(stale_res["state"], "offline")

            with patch.object(wd, "_service_active", return_value=True), \
                 patch.object(wd, "_port_open", side_effect=AssertionError("_port_open must not run in native mode")), \
                 patch.object(wd, "_bot_connected_recently", return_value=(True, 1)), \
                 patch.object(wd, "_web_health", return_value={"local": {"ok": True, "status": 200}, "public": {"ok": True, "status": 200}}), \
                 patch.object(wd, "_probe_extra", return_value={}):
                self.assertEqual(wd.collect_issues(), [])
                wstat = wd.status()
                self.assertEqual(wstat["status"], "ok")
                self.assertIn("QQ 桌面通道（本机桌面）", [item["name"] for item in wstat["checklist"]])

        # Native text-only ws returns None cleanly without calling onebot_call
        class _NativeWS:
            native_text_only = True

        with patch.object(bridge, "onebot_call", new=AsyncMock(side_effect=AssertionError("must not call onebot_call"))):
            self.assertIsNone(await bridge.fetch_group_list(_NativeWS()))

        # promote_live stops experimental desktop units before starting qqbot
        ha_dir = str(ROOT / "deploy" / "ha")
        if ha_dir not in sys.path:
            sys.path.insert(0, ha_dir)
        import promote_us
        import ha_common

        standby = Path(self.dir) / "standby"
        live = Path(self.dir) / "live"
        napcat_dir = Path(self.dir) / "napcat"
        standby.mkdir(parents=True, exist_ok=True)
        live.mkdir(parents=True, exist_ok=True)
        (standby / "config.env").write_text("BOT_QQ_UID=10001\n", encoding="utf-8")
        (standby / "config.us.override.env").write_text("DATA_DIR=/tmp/x\n", encoding="utf-8")

        seen_cmds = []

        def fake_run(cmd, *args, **kwargs):
            seen_cmds.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with patch.object(ha_common, "get_cfg", return_value=""), \
             patch.object(promote_us, "check_standby_readiness", return_value={"ready": True, "db_count": 1, "sync_age_sec": 5}), \
             patch.object(promote_us.subprocess, "run", side_effect=fake_run), \
             patch.object(promote_us, "open", create=True, return_value=io.StringIO()), \
             patch.object(promote_us.subprocess, "Popen"):
            out = promote_us.promote_live(standby_dir=str(standby), live_dir=str(live), napcat_dir=str(napcat_dir))
        self.assertTrue(out["promoted"])
        stop_idx = seen_cmds.index(["systemctl", "stop", "qingyi-native-qq-desktop.service"])
        start_idx = seen_cmds.index(["systemctl", "start", "qqbot"])
        self.assertLess(stop_idx, start_idx)

    async def test_media_path_boundary_and_content_free_replay(self):
        import onebot_trace

        storage = Path(self.dir)
        media_root = storage / "allowed"
        media_root.mkdir()
        source = storage / "outside.png"
        source.write_bytes(_make_png_bytes())
        (media_root / "invalid.png").write_bytes(b"not an image")
        with patch.dict(os.environ, {"DATA_DIR": self.dir,
                                    "ONEBOT_MEDIA_ROOT_MAP": f"/remote={media_root}"}):
            self.assertEqual(await nc.fetch_image_as_dataurl(source.as_uri(), _allow_napcat=False), "")
            self.assertEqual(await nc.fetch_image_as_dataurl("/remote/invalid.png", _allow_napcat=False), "")
            event = {"message_type": "group", "message_id": 89671, "user_id": 97541,
                     "message": "私密测试正文[CQ:image,file=fixture]"}
            onebot_trace.message(event, obt.message_segments(event))
            onebot_trace.reply("get_image", {"retcode": 0, "status": "ok", "data": {"file": "sensitive"}}, 0.1)
        file = storage / "qq_transport_shapes.ndjson"
        captured = file.read_text(encoding="utf-8")
        for forbidden in ("私密测试正文", "89671", "97541", "sensitive"):
            self.assertNotIn(forbidden, captured)
        self.assertEqual(onebot_trace.replay(file, obt.message_segments),
                         {"ok": True, "group": 1, "private": 0, "replies": 1})

    def test_asr_runtime_model_override_and_temp_cleanup(self):
        wav_path = Path(self.dir) / "input.wav"
        wav_path.write_bytes(_make_wav_bytes(sample_rate=16000))
        cfg_path = Path(self.dir) / "models_config.json"
        cfg_path.write_text(json.dumps({"asr": {"model": "custom-16k-model", "api_key": "k_test"}}), encoding="utf-8")

        seen = {}
        fake_rec_inst = MagicMock()
        fake_resp = MagicMock(status_code=200)
        fake_resp.get_sentence.return_value = [{"text": "自定义模型识别结果"}]
        fake_rec_inst.call.side_effect = lambda path_arg: (seen.update(use_path=path_arg), fake_resp)[1]

        def fake_recognition(model=None, format=None, sample_rate=None, callback=None):
            seen["model"] = model
            seen["sample_rate"] = sample_rate
            return fake_rec_inst

        fake_asr_mod = MagicMock(Recognition=fake_recognition)
        fake_dashscope = MagicMock()
        with patch.dict(sys.modules, {"dashscope": fake_dashscope, "dashscope.audio": MagicMock(), "dashscope.audio.asr": fake_asr_mod}), \
             patch.object(asr, "_DONE", {"ready": False}):
            res = asr._transcribe_impl(str(wav_path))

        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "自定义模型识别结果")
        self.assertEqual(seen["model"], "custom-16k-model")
        self.assertEqual(seen["sample_rate"], 16000)
        # Temporary resampled wav must be cleaned up automatically
        self.assertFalse(os.path.exists(seen["use_path"]))


class DirectChatPwaVoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dchat_voice_")
        self._old_env = {k: os.environ.get(k) for k in ("DATA_DIR", "PERSONA_DATA_DIR", "QQ_DRY_RUN", "ASR_API_KEY")}
        os.environ["DATA_DIR"] = self.dir
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.dir, "persona")
        os.environ["QQ_DRY_RUN"] = "1"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)

        from flask import Flask
        import ceylan_dashboard
        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test-secret"
        ceylan_dashboard.install(app, {})
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_media_upload_audio_validation_and_traversal_block(self):
        wav = _make_wav_bytes()
        for ext, magic in (
            ("wav", wav),
            ("ogg", b"OggS" + b"\x00" * 20),
            ("webm", b"\x1a\x45\xdf\xa3" + b"\x00" * 20),
            ("mp3", b"ID3\x03\x00" + b"\x00" * 20),
            ("m4a", b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 20),
        ):
            saved = mu.save_audio_upload(magic, f"clip.{ext}", storage_dir=os.path.join(self.dir, "uploads"))
            tok = mu.audio_token(saved, storage_dir=os.path.join(self.dir, "uploads"))
            self.assertTrue(tok.startswith("audio/"))
            self.assertEqual(mu.resolve_audio(tok, storage_dir=os.path.join(self.dir, "uploads")), saved)

        # Spoofed extension / dangerous double ext / size limit / traversal
        with self.assertRaises(ValueError):
            mu.save_audio_upload(wav, "evil.mp3")
        with self.assertRaises(ValueError):
            mu.save_audio_upload(wav, "shell.php.wav")
        with patch.object(mu, "MAX_AUDIO_BYTES", 10):
            with self.assertRaises(ValueError):
                mu.save_audio_upload(wav, "big.wav")
        self.assertEqual(mu.resolve_audio("../etc/passwd"), "")
        self.assertEqual(mu.resolve_audio("2026-11-29/abcdef12.wav"), "")

    async def test_web_upload_playback_csp_and_asr_handler(self):
        wav = _make_wav_bytes()
        # Unauth rejected
        self.assertEqual(self.client.get("/admin/api/direct-chat/audio?name=audio/2026-11-29/abcdef12.wav").status_code, 401)

        # Observer forbidden from sending voice
        with self.client.session_transaction() as s:
            s["ceylan_admin"] = True
            s["ceylan_role"] = "observer"
        r_obs = self.client.post(
            "/admin/api/direct-chat/send",
            data={"audio": (io.BytesIO(wav), "voice.wav")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_obs.status_code, 403)

        # Admin upload succeeds + CSP allows media-src 'self' blob:
        with self.client.session_transaction() as s:
            s["ceylan_admin"] = True
            s["ceylan_role"] = "admin"
        page = self.client.get("/admin/chat")
        self.assertIn("media-src 'self' blob:;", page.headers.get("Content-Security-Policy", ""))
        self.assertIn("dc-voice-btn", page.get_data(as_text=True))

        up = self.client.post(
            "/admin/api/direct-chat/send",
            data={"audio": (io.BytesIO(wav), "voice.wav"), "audio_duration": "3.2"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200)
        msg = up.get_json()["message"]
        audio_mark = msg["audio"]
        self.assertTrue(audio_mark.startswith("audio/"))
        self.assertEqual(msg["audio_duration"], 3.2)

        play = self.client.get("/admin/api/direct-chat/audio?name=" + audio_mark)
        self.assertEqual(play.status_code, 200)
        self.assertEqual(play.mimetype, "audio/wav")
        play.close()

        self.assertEqual(self.client.get("/admin/api/direct-chat/audio?name=../../etc/passwd").status_code, 404)

        # Handler transcribes audio, persists transcript on user message, and passes to ask_openclaw
        seen = []

        async def fake_asr(path, **kwargs):
            seen.append(("asr", path))
            return {"ok": True, "text": "主人刚下课好累呀"}

        async def fake_ask(user_key, prompt_text, **kwargs):
            seen.append(("ask", prompt_text, kwargs.get("context_note", "")))
            return "辛苦啦，快坐下歇会儿。"

        orig_masters = set(bridge.MASTER_QQ_IDS)
        bridge.MASTER_QQ_IDS = {"1000000001"}
        try:
            await dch.process_requests({
                "master_qq_ids": bridge.MASTER_QQ_IDS,
                "admin_qq_ids": set(),
                "master_display_name": "主人",
                "image_url_to_openai_ref": bridge.image_url_to_openai_ref,
                "transcribe_audio": fake_asr,
                "remember_private_images": bridge.remember_private_images,
                "record_private_observation": bridge._record_private_observation,
                "affection_turn": bridge._affection_turn,
                "turn_versions": bridge._TURN_VERSIONS,
                "turn_context": bridge._TURN_CONTEXT,
                "ask_openclaw": fake_ask,
                "sticker_wish": bridge.STICKER_WISH,
                "flirt_burst": bridge.FLIRT_BURST,
                "pending_deliveries": bridge._PENDING_DELIVERIES,
                "record_delivered": bridge._record_delivered,
                "save_histories": bridge.save_histories,
            })
        finally:
            bridge.MASTER_QQ_IDS = orig_masters

        self.assertEqual(seen[0][0], "asr")
        self.assertEqual(seen[1][0], "ask")
        self.assertEqual(seen[1][1], "主人刚下课好累呀")
        self.assertIn("语音", seen[1][2])

        snap = dc.snapshot()
        user_msg = [m for m in snap["messages"] if m["role"] == "user"][-1]
        self.assertEqual(user_msg.get("transcript"), "主人刚下课好累呀")
        self.assertEqual(user_msg.get("text"), "主人刚下课好累呀")
        assistant_msg = [m for m in snap["messages"] if m["role"] == "assistant"][-1]
        self.assertIn("辛苦啦", assistant_msg["text"])

        # ASR failure falls back gracefully without calling ask_openclaw
        enq2 = dc.enqueue_user_message(audio=audio_mark, audio_duration=2.0)
        self.assertIsNotNone(enq2)

        async def fail_asr(path, **kwargs):
            return {"ok": False, "error": "empty_transcript"}

        await dch.process_requests({
            "master_qq_ids": {"1000000001"},
            "admin_qq_ids": set(),
            "master_display_name": "主人",
            "image_url_to_openai_ref": bridge.image_url_to_openai_ref,
            "transcribe_audio": fail_asr,
            "remember_private_images": bridge.remember_private_images,
            "record_private_observation": bridge._record_private_observation,
            "affection_turn": bridge._affection_turn,
            "turn_versions": bridge._TURN_VERSIONS,
            "turn_context": bridge._TURN_CONTEXT,
            "ask_openclaw": AsyncMock(side_effect=AssertionError("ask_openclaw should not be called when empty ASR fails")),
            "sticker_wish": bridge.STICKER_WISH,
            "flirt_burst": bridge.FLIRT_BURST,
            "pending_deliveries": bridge._PENDING_DELIVERIES,
            "record_delivered": bridge._record_delivered,
            "save_histories": bridge.save_histories,
        })
        last_reply = [m for m in dc.snapshot()["messages"] if m["role"] == "assistant"][-1]
        self.assertIn("没听清", last_reply["text"])


if __name__ == "__main__":
    unittest.main()
