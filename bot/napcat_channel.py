"""
NapCat 主动接口辅助：通过已登录的 OneBot WebSocket 取 QQ 图片、执行需要登录态的操作。

QQ CDN 链接（multimedia.nt.qq.com.cn / gchat.qpic.cn 等）外部服务器抓不到，必须让
已登录的 NapCat 用 get_image 去取，返回 base64 再交给视觉模型。
"""
import asyncio
import base64
import json
import os
import tempfile
import time
import uuid
import zlib
from typing import Optional
from urllib.parse import urljoin, urlsplit

import onebot_trace


class OneBotChannel:
    """持有活跃 ws + send_lock，提供请求-响应式调用（靠 echo 匹配回包）与协议探活指标。"""

    _CORE_ACTIONS = frozenset({
        "get_login_info",
        "get_status",
        "get_version_info",
        "send_private_msg",
        "send_group_msg",
        "send_msg",
        "get_image",
        "get_record",
    })

    def __init__(self):
        self.ws = None
        self.lock = None          # 复用 bridge 的 send_lock
        self._pending = {}        # echo -> Future
        self._loop = None
        self.connected_since = 0.0
        self.last_rx_ts = 0.0
        self.last_tx_ts = 0.0
        self.reconnect_count = 0
        self.backend_name = "OneBot v11"
        self.endpoint = ""
        self.capabilities = {}
        self.version_info = {}
        self._unsupported_actions = set()

    def bind(self, ws, send_lock=None, backend_name=None, endpoint=None):
        now = time.time()
        self.ws = ws
        self.lock = send_lock
        self.connected_since = now
        self.last_rx_ts = now
        self.last_tx_ts = now
        self.capabilities = {}
        self.version_info = {}
        self._unsupported_actions.clear()
        if backend_name:
            self.backend_name = str(backend_name)
        if endpoint:
            self.endpoint = str(endpoint)
        try:
            self._loop = asyncio.get_event_loop()
        except RuntimeError:
            self._loop = None

    def unbind(self, ws=None):
        if ws is None or ws is self.ws:
            self.ws = None
            self.capabilities = {}
            self.version_info = {}
            self._unsupported_actions.clear()
            # 唤醒所有等待者，避免悬挂
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_result(None)
            self._pending.clear()

    def mark_unsupported(self, action: str):
        act = str(action or "").strip()
        if act and act not in self._CORE_ACTIONS:
            self._unsupported_actions.add(act)

    def is_supported(self, action: str) -> bool:
        act = str(action or "").strip()
        return act not in self._unsupported_actions

    def mark_rx(self):
        self.last_rx_ts = time.time()

    @property
    def connected(self) -> bool:
        return self.ws is not None and getattr(self.ws, "native_ready", True) is not False

    def metrics(self) -> dict:
        now = time.time()
        metrics = {
            "connected": self.connected,
            "backend_name": self.backend_name,
            "endpoint": self.endpoint,
            "connected_since": self.connected_since,
            "uptime_seconds": round(max(0.0, now - self.connected_since), 1) if (self.connected and self.connected_since) else 0.0,
            "last_rx_age_sec": round(max(0.0, now - self.last_rx_ts), 1) if self.last_rx_ts else None,
            "last_tx_age_sec": round(max(0.0, now - self.last_tx_ts), 1) if self.last_tx_ts else None,
            "reconnect_count": int(self.reconnect_count or 0),
            "version_info": dict(self.version_info),
            "capabilities": dict(self.capabilities),
            "unsupported_actions": sorted(self._unsupported_actions),
        }
        if getattr(self.ws, "native_text_only", False) is True:
            metrics["desktop"] = self.ws.diagnostics()
        return metrics

    async def probe_capabilities(self, timeout=4.0) -> dict:
        """Probe backend version & optional media flags safely without assuming NapCat."""
        if self.ws is None:
            return {}
        try:
            ver = await self.call("get_version_info", {}, timeout=timeout)
            if isinstance(ver, dict) and ver.get("status") == "ok" and isinstance(ver.get("data"), dict):
                vd = ver["data"]
                self.version_info = {
                    "app_name": str(vd.get("app_name") or ""),
                    "app_version": str(vd.get("app_version") or ""),
                    "protocol_version": str(vd.get("protocol_version") or ""),
                }
        except Exception:
            pass
        for cap_action in ("can_send_image", "can_send_record"):
            val = None
            try:
                resp = await self.call(cap_action, {}, timeout=timeout)
                if isinstance(resp, dict) and resp.get("status") == "ok":
                    raw_data = resp.get("data")
                    if isinstance(raw_data, dict) and "yes" in raw_data:
                        val = bool(raw_data.get("yes"))
                    elif isinstance(raw_data, bool):
                        val = raw_data
            except Exception:
                val = None
            self.capabilities[cap_action] = val
        return {"version_info": dict(self.version_info), "capabilities": dict(self.capabilities)}

    async def check_liveness(self, timeout=8.0) -> bool:
        """Send standard OneBot v11 get_login_info to detect half-open/stalled sockets."""
        if self.ws is None:
            return False
        resp = await self.call("get_login_info", {}, timeout=timeout)
        return isinstance(resp, dict) and resp.get("status") == "ok"

    async def call(self, action, params=None, timeout=15.0, *, operation_key=None):
        """发送一个 action 并等待同 echo 的回包 dict；失败返回 None。"""
        if self.ws is None:
            return None
        if not self.is_supported(action):
            return None
        echo = str(uuid.uuid4())
        payload = {"action": action, "params": params or {}, "echo": echo}
        if operation_key is not None and getattr(self.ws, "native_text_only", False) is True:
            payload["operation_key"] = operation_key
        fut = (self._loop or asyncio.get_event_loop()).create_future()
        self._pending[echo] = fut
        started = time.monotonic()
        resp = None
        try:
            self.last_tx_ts = time.time()
            if self.lock:
                async with self.lock:
                    await self.ws.send(json.dumps(payload, ensure_ascii=False))
            else:
                await self.ws.send(json.dumps(payload, ensure_ascii=False))
            resp = await asyncio.wait_for(fut, timeout=timeout)
            if isinstance(resp, dict) and resp.get("status") != "ok":
                try:
                    rc = int(resp.get("retcode") or 0)
                except (TypeError, ValueError):
                    rc = 0
                descriptions = [str(resp.get(key) or "").strip().lower() for key in ("wording", "message")]
                absent = any(value in {"not found", "unsupported"} or any(
                    marker in value for marker in ("unknown action", "api not found", "unsupported action", "action not found"))
                    for value in descriptions)
                if rc in (1404, 404) or absent:
                    self.mark_unsupported(action)
            return resp
        except asyncio.TimeoutError:
            return None
        except Exception as e:
            print("[OneBotChannel.call 失败] %s %s" % (action, e), flush=True)
            return None
        finally:
            self._pending.pop(echo, None)
            if onebot_trace.enabled():
                await asyncio.to_thread(onebot_trace.reply, action, resp, time.monotonic() - started)

    def feed(self, msg) -> bool:
        """由接收循环调用：若该帧是某命令的回包，唤醒等待者并返回 True（不当普通事件处理）。"""
        self.last_rx_ts = time.time()
        echo = msg.get("echo") if isinstance(msg, dict) else None
        if echo and echo in self._pending:
            fut = self._pending.pop(echo)
            if not fut.done():
                fut.set_result(msg)
            return True
        return False


# 全局单例，bridge 连接时 bind，各处直接用
channel = OneBotChannel()


QQ_CDN_HOSTS = ("multimedia.nt.qq.com.cn", "gchat.qpic.cn", "c2cpicdw.qpic.cn",
                "p.qpic.cn", "snsimg.qpic.cn", "avatar")


def is_qq_cdn_url(url: str) -> bool:
    u = (url or "").lower()
    return any(h in u for h in QQ_CDN_HOSTS)


def _sniff_image_mime(raw: bytes) -> str:
    if raw.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if raw.startswith(b"\x89PNG"):
        return "image/png"
    if raw.startswith(b"GIF8"):
        return "image/gif"
    if raw.startswith(b"BM"):
        return "image/bmp"
    if raw[0:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return ""


_IMAGE_MAX_BYTES = 8 * 1024 * 1024
_RECORD_MAX_BYTES = 10 * 1024 * 1024


def _decode_media_b64(value, budget):
    text = str(value or "").strip()
    if text.startswith("base64://"):
        text = text[9:]
    elif text.startswith("data:"):
        header, sep, text = text.partition(",")
        if not sep or not header.lower().endswith(";base64"):
            return b""
    if len(text) > ((budget + 2) // 3) * 4:
        return b""
    try:
        raw = base64.b64decode("".join(text.split()), validate=True)
    except ValueError:
        return b""
    return raw if len(raw) <= budget else b""


def _image_dataurl(raw):
    mime = _sniff_image_mime(raw)
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii")) if mime else ""


def _read_local_image(ref):
    from onebot_transport import resolve_media_file
    path = resolve_media_file(ref, _IMAGE_MAX_BYTES)
    if path is None:
        return ""
    try:
        with path.open("rb") as stream:
            raw = stream.read(_IMAGE_MAX_BYTES + 1)
        return _image_dataurl(raw) if len(raw) <= _IMAGE_MAX_BYTES else ""
    except OSError as exc:
        print("[读本地图片失败] " + type(exc).__name__, flush=True)
        return ""


async def _download_media(url, budget):
    import httpx
    from web_read import _public_host, safe_url
    current = safe_url(url)
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False,
                                     headers={"Accept-Encoding": "identity"}) as client:
            for _ in range(4):
                if not current or not await asyncio.to_thread(_public_host, urlsplit(current).hostname):
                    return b""
                async with client.stream("GET", current) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        current = safe_url(urljoin(current, location)) if location else ""
                        continue
                    if not 200 <= response.status_code < 300:
                        return b""
                    enc = (response.headers.get("content-encoding", "identity")
                           .split(",")[0].strip().lower() or "identity")
                    if enc not in ("identity", "gzip", "deflate"):
                        return b""
                    if enc == "identity":
                        size = response.headers.get("content-length", "")
                        if size and (not size.isascii() or not size.isdigit() or len(size) > 10 or int(size) > budget):
                            return b""
                        body = bytearray()
                        async for chunk in response.aiter_raw(chunk_size=65536):
                            if len(body) + len(chunk) > budget:
                                return b""
                            body.extend(chunk)
                        return bytes(body)
                    decomp = zlib.decompressobj(16 + zlib.MAX_WBITS if enc == "gzip" else zlib.MAX_WBITS)
                    body = bytearray()
                    raw_seen = 0
                    async for chunk in response.aiter_raw(chunk_size=65536):
                        raw_seen += len(chunk)
                        if raw_seen > budget:
                            return b""
                        avail = budget - len(body)
                        part = decomp.decompress(chunk, avail + 1)
                        if len(body) + len(part) > budget or decomp.unconsumed_tail:
                            return b""
                        body.extend(part)
                    tail = decomp.flush(budget - len(body) + 1)
                    if len(body) + len(tail) > budget:
                        return b""
                    body.extend(tail)
                    return bytes(body)
    except (OSError, ValueError, zlib.error, httpx.HTTPError) as exc:
        print("[取媒体下载失败] " + type(exc).__name__, flush=True)
    return b""


async def fetch_image_as_dataurl(url: str, _allow_napcat: bool = True) -> str:
    """把图片标识变成 data:image/...;base64,... 。

    兼容 NapCat、LLOneBot、Lagrange.OneBot 等多种 OneBot v11 后端：
    支持 base64://、file:// 本地路径/容器路径重映射、get_image、以及受限大小的 HTTP 兜底。
    """
    ref = (url or "").strip()
    if not ref:
        return ""
    if ref.startswith(("data:image/", "base64://")):
        return _image_dataurl(_decode_media_b64(ref, _IMAGE_MAX_BYTES))

    if not ref.startswith(("http://", "https://")):
        image = _read_local_image(ref)
        if image:
            return image

    # 首选：OneBot get_image -> base64 / 本地文件路径（支持前缀重映射）/ 刷新 URL
    if _allow_napcat and channel.connected:
        resp = await channel.call("get_image", {"file": ref}, timeout=25.0)
        data = (resp or {}).get("data")
        if isinstance(data, dict):
            b = data.get("base64")
            if b:
                image = _image_dataurl(_decode_media_b64(b, _IMAGE_MAX_BYTES))
                if image:
                    return image
            for key in ("file", "path", "url"):
                candidate = str(data.get(key) or "")
                if candidate and candidate != ref:
                    image = await fetch_image_as_dataurl(candidate, _allow_napcat=False)
                    if image:
                        return image

    # 兜底：机器人自己下 http(s) url（严格限制 8 MB）
    if ref.startswith(("http://", "https://")):
        return _image_dataurl(await _download_media(ref, _IMAGE_MAX_BYTES))
    return ""


def _sniff_audio_ext(raw: bytes) -> str:
    b = bytes(raw or b"")[:32]
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        return "wav"
    if b[:4] == b"OggS":
        return "ogg"
    if b[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if b[:3] == b"ID3" or (len(b) >= 2 and b[0] == 0xFF and (b[1] & 0xE0) == 0xE0):
        return "mp3"
    if b[4:8] == b"ftyp":
        return "m4a"
    if b.startswith(b"#!SILK") or b.startswith(b"\x02#!SILK"):
        return "silk"
    if b.startswith(b"#!AMR"):
        return "amr"
    return "bin"


def _write_temp_audio(raw: bytes) -> str:
    ext = _sniff_audio_ext(raw)
    if len(raw) > _RECORD_MAX_BYTES or ext == "bin":
        return ""
    suffix = "." + ext
    fd, path = tempfile.mkstemp(prefix="ob_rec_", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        return path
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(path)
        except OSError:
            pass
        return ""


def _decode_audio_b64_to_temp(b64_str: str) -> str:
    return _write_temp_audio(_decode_media_b64(b64_str, _RECORD_MAX_BYTES))


async def _download_audio_url_to_temp(url: str) -> str:
    return _write_temp_audio(await _download_media(url, _RECORD_MAX_BYTES))


def _local_audio(ref):
    from onebot_transport import resolve_media_file
    path = resolve_media_file(ref, _RECORD_MAX_BYTES)
    if path is not None:
        try:
            with path.open("rb") as stream:
                if _sniff_audio_ext(stream.read(32)) != "bin":
                    return str(path)
        except OSError:
            pass
    return ""


async def fetch_record_file(rec_seg: dict, *, timeout: float = 30.0) -> tuple[str, bool]:
    """Resolve an incoming OneBot record/audio segment to `(local_path, is_temp)`."""
    if not isinstance(rec_seg, dict):
        return "", False

    # 1. 本地已有路径或跨容器挂载映射
    for key in ("path", "file"):
        val = str(rec_seg.get(key) or "").strip()
        if not val or val.startswith(("http://", "https://", "base64://")):
            continue
        mapped = _local_audio(val)
        if mapped:
            return mapped, False

    # 2. base64:// 内联音频
    for key in ("file", "url"):
        val = str(rec_seg.get(key) or "").strip()
        if val.startswith(("base64://", "data:audio/")):
            tmp = _decode_audio_b64_to_temp(val)
            if tmp:
                return tmp, True

    # 3. 兼容多种 OneBot 后端的 get_record 格式协商（wav -> mp3 -> raw）
    file_ref = str(rec_seg.get("file") or "").strip()
    if channel.connected and file_ref:
        attempts = (
            {"file": file_ref, "out_format": "wav"},
            {"file": file_ref, "out_format": "mp3"},
            {"file": file_ref},
        )
        for params in attempts:
            try:
                resp = await channel.call("get_record", params, timeout=timeout)
            except Exception:
                resp = None
            data = (resp or {}).get("data") if isinstance(resp, dict) else None
            if not isinstance(data, dict):
                continue
            b64 = data.get("base64")
            if b64:
                tmp = _decode_audio_b64_to_temp(str(b64))
                if tmp:
                    return tmp, True
            for key in ("file", "path"):
                lp = str(data.get(key) or "").strip()
                if lp and not lp.startswith(("http://", "https://")):
                    mapped = _local_audio(lp)
                    if mapped:
                        return mapped, False
            d_url = str(data.get("url") or "").strip()
            if d_url.startswith(("http://", "https://")):
                tmp = await _download_audio_url_to_temp(d_url)
                if tmp:
                    return tmp, True

    # 4. 段本身携带的 HTTP(S) url 兜底
    for key in ("url", "file"):
        val = str(rec_seg.get(key) or "").strip()
        if val.startswith(("http://", "https://")):
            tmp = await _download_audio_url_to_temp(val)
            if tmp:
                return tmp, True

    return "", False
