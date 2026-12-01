"""Generic OneBot v11 WebSocket transport & backend-agnostic health probe.

Decouples the bridge, probe, watchdog, and web console from NapCat-specific
container assumptions while remaining 100% compatible with existing NapCat setups.
"""
import asyncio
import inspect
import json
import os
import re
import socket
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlparse, urlunparse


_CQ_TOKEN = re.compile(r"\[CQ:([a-zA-Z][a-zA-Z0-9_]*)(?:,([^\]]{0,10000}))?\]")


def _cq_decode(value, *, field=False):
    if field:
        value = value.replace("&#44;", ",")
    return value.replace("&#91;", "[").replace("&#93;", "]").replace("&amp;", "&")


def message_segments(event):
    """Normalize OneBot array and legacy CQ-string events to the same shape."""
    message = event.get("message")
    if not isinstance(message, (str, list)) or not message:
        message = event.get("raw_message") or ""
    if isinstance(message, list):
        return [seg for seg in message if isinstance(seg, dict) and isinstance(seg.get("data"), dict)]
    if not isinstance(message, str):
        return []
    out = []
    pos = 0
    for match in _CQ_TOKEN.finditer(message):
        if match.start() > pos:
            out.append({"type": "text", "data": {"text": _cq_decode(message[pos:match.start()])}})
        data = {}
        for field in (match[2] or "").split(","):
            key, sep, value = field.partition("=")
            if sep:
                data[key] = _cq_decode(value, field=True)
        out.append({"type": match[1], "data": data})
        pos = match.end()
    if pos < len(message):
        out.append({"type": "text", "data": {"text": _cq_decode(message[pos:])}})
    return out


def _clean_int(raw, default, lo, hi):
    try:
        val = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def _clean_float(raw, default, lo, hi):
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def parse_ws_endpoint(ws_url=None):
    """Parse OneBot WebSocket URL into (scheme, host, port, path)."""
    url = str(ws_url if ws_url is not None else os.getenv("ONEBOT_WS", "ws://127.0.0.1:3001")).strip()
    if not url:
        url = "ws://127.0.0.1:3001"
    if "://" not in url:
        url = "ws://" + url
    parsed = urlparse(url)
    scheme = (parsed.scheme or "ws").lower()
    host = parsed.hostname or "127.0.0.1"
    default_port = 443 if scheme == "wss" else 80
    if parsed.port is not None:
        port = parsed.port
    elif ":" not in parsed.netloc and host in ("127.0.0.1", "localhost", "::1"):
        port = 3001
    else:
        port = default_port
    return {
        "url": url,
        "scheme": scheme,
        "host": host,
        "port": int(port),
        "path": parsed.path or "/",
    }


def redact_ws_url(ws_url):
    """Return ws URL with sensitive query params (access_token/token/secret) masked."""
    raw = str(ws_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        if not parsed.query:
            return raw
        masked = []
        for k, v in parse_qsl(parsed.query, keep_blank_values=True):
            kl = k.lower()
            if any(s in kl for s in ("token", "secret", "auth", "key", "pass")):
                masked.append((k, "***"))
            else:
                masked.append((k, v))
        return urlunparse(parsed._replace(query=urlencode(masked)))
    except Exception:
        return raw.split("?", 1)[0]


def parse_media_root_map(raw=None):
    """Parse ONEBOT_MEDIA_ROOT_MAP (remote=local;...) ordered longest-remote-prefix-first."""
    text = str(os.getenv("ONEBOT_MEDIA_ROOT_MAP", "") if raw is None else raw).strip()
    if not text:
        return []
    pairs = []
    for chunk in re.split(r"[;,]+", text):
        part = chunk.strip()
        if not part or "=" not in part:
            continue
        remote, local = part.split("=", 1)
        r = remote.strip().replace("\\", "/").rstrip("/")
        l = local.strip().rstrip("/\\")
        if r and l:
            pairs.append((r, l))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


def remap_media_path(path, root_map=None):
    """Normalize local or file:// media path and apply remote->local root mapping."""
    raw = str(path or "").strip()
    if not raw:
        return ""
    if raw.lower().startswith("file://"):
        parsed = urlparse(raw)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            return ""
        decoded = unquote(parsed.path or "")
        if re.match(r"^/[a-zA-Z]:/", decoded):
            decoded = decoded[1:]
        raw = decoded
    norm = raw.replace("\\", "/")
    pairs = parse_media_root_map() if root_map is None else list(root_map)
    for remote, local in pairs:
        rem = str(remote or "").replace("\\", "/").rstrip("/")
        loc = str(local or "").rstrip("/\\")
        if not rem or not loc:
            continue
        matched = (norm == rem or norm.startswith(rem + "/"))
        if not matched and os.name == "nt":
            low = norm.lower()
            rem_low = rem.lower()
            matched = (low == rem_low or low.startswith(rem_low + "/"))
        if matched:
            suffix = norm[len(rem):].lstrip("/")
            joined = os.path.join(loc, suffix.replace("/", os.sep)) if suffix else loc
            return os.path.normpath(joined)
    return os.path.normpath(raw)


def resolve_media_file(ref, budget):
    """Return a bounded regular file under a configured media mount or app media root."""
    pairs = parse_media_root_map()
    data = Path(os.getenv("DATA_DIR", "./data"))
    roots = [data / name for name in ("media", "uploads", "share")]
    roots.extend(Path(local) for _, local in pairs)
    roots.extend(Path(value.strip()) for value in os.getenv("ONEBOT_MEDIA_LOCAL_ROOTS", "").split(";")
                 if value.strip())
    try:
        path = remap_media_path(ref, pairs)
        if not path or not Path(path).is_absolute():
            return None
        target = Path(path).resolve(strict=True)
        if (not any(target.is_relative_to(root.resolve()) for root in roots)
                or not target.is_file() or not 0 < target.stat().st_size <= budget):
            return None
        return target
    except (OSError, ValueError, RuntimeError):
        return None


def load_config():
    """Read generic OneBot v11 connection & backend settings from environment."""
    ep = parse_ws_endpoint(os.getenv("ONEBOT_WS", "ws://127.0.0.1:3001"))
    mode = (os.getenv("ONEBOT_BACKEND_MODE", "auto") or "auto").strip().lower()
    if mode not in ("auto", "napcat", "onebot", "native"):
        mode = "auto"
    default_name = {"napcat": "NapCat (OneBot v11)", "native": "QQ 桌面通道"}.get(mode, "OneBot v11")
    backend_name = (os.getenv("ONEBOT_BACKEND_NAME", "") or default_name).strip()
    token = (os.getenv("ONEBOT_ACCESS_TOKEN", "") or os.getenv("ONEBOT_TOKEN", "")).strip()
    return {
        "ws_url": ep["url"],
        "redacted_url": "local-desktop" if mode == "native" else redact_ws_url(ep["url"]),
        "scheme": ep["scheme"],
        "host": ep["host"],
        "port": ep["port"],
        "access_token": token,
        "backend_mode": mode,
        "backend_name": backend_name,
        "qr_path": (os.getenv("ONEBOT_QR_PATH", "") or "").strip(),
        "qr_url": (os.getenv("ONEBOT_QR_URL", "") or "").strip(),
        "media_root_map": parse_media_root_map(),
        "heartbeat_seconds": _clean_int(os.getenv("ONEBOT_HEARTBEAT_SECONDS", "60"), 60, 15, 600),
        "reconnect_base": _clean_float(os.getenv("ONEBOT_RECONNECT_BASE", "2.0"), 2.0, 1.0, 30.0),
        "reconnect_max": _clean_float(os.getenv("ONEBOT_RECONNECT_MAX", "30.0"), 30.0, 5.0, 300.0),
    }


def connection(cfg, ws_url, websockets_mod):
    if cfg["backend_mode"] != "native":
        kwargs = ws_connect_kwargs(cfg, websockets_mod=websockets_mod)
        return websockets_mod.connect(ws_url, **kwargs)
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from desktop.qq_native.transport import connect
    data = Path(os.getenv("DATA_DIR", "./data"))
    config = os.getenv("QQ_NATIVE_CONFIG", "").strip() or data / "qq_native" / "config.json"
    return connect(config, data / "qq_native" / "transport.sqlite3")


def ws_connect_kwargs(cfg=None, websockets_mod=None, **extra):
    """Build kwargs for websockets.connect(), handling token header across library versions."""
    c = cfg or load_config()
    kw = {
        "ping_interval": 20,
        "ping_timeout": 20,
        "max_size": 4 * 1024 * 1024,
    }
    kw.update(extra)
    token = str(c.get("access_token") or "").strip()
    if token:
        headers = {"Authorization": "Bearer " + token}
        param_name = "additional_headers"
        if websockets_mod is not None:
            try:
                sig = inspect.signature(websockets_mod.connect)
                if "additional_headers" not in sig.parameters and "extra_headers" in sig.parameters:
                    param_name = "extra_headers"
            except Exception:
                pass
        kw[param_name] = headers
    return kw


def tcp_endpoint_open(ws_url=None, timeout=2.0):
    """Check whether the configured OneBot TCP endpoint is reachable."""
    ep = parse_ws_endpoint(ws_url)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(float(timeout))
    try:
        sock.connect((ep["host"], int(ep["port"])))
        return True
    except Exception:
        return False
    finally:
        try:
            sock.close()
        except Exception:
            pass


async def _onebot_call_over_ws(ws, action, params=None, timeout=5.0, echo_prefix="probe"):
    echo = "%s-%s" % (echo_prefix, action)
    await ws.send(json.dumps({"action": action, "params": params or {}, "echo": echo}))
    deadline = time.monotonic() + float(timeout)
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return {"status": "failed", "error": "timeout"}
        raw = await asyncio.wait_for(ws.recv(), timeout=left)
        try:
            pkt = json.loads(raw)
        except Exception:
            continue
        if isinstance(pkt, dict) and pkt.get("echo") == echo:
            return pkt


def probe_onebot_ws(ws_url=None, access_token=None, timeout=5.0):
    """Actively probe an arbitrary OneBot v11 WS endpoint with get_login_info & get_status."""
    cfg = load_config()
    if ws_url:
        ep = parse_ws_endpoint(ws_url)
        cfg["ws_url"] = ep["url"]
        cfg["redacted_url"] = redact_ws_url(ep["url"])
        cfg["host"] = ep["host"]
        cfg["port"] = ep["port"]
    if access_token is not None:
        cfg["access_token"] = str(access_token).strip()

    async def _go():
        import websockets
        kw = ws_connect_kwargs(
            cfg,
            websockets_mod=websockets,
            open_timeout=float(timeout),
            close_timeout=2.0,
        )
        # Keep short timeouts strictly bounded for probes.
        kw.pop("ping_interval", None)
        kw.pop("ping_timeout", None)
        async with websockets.connect(cfg["ws_url"], **kw) as ws:
            info = await _onebot_call_over_ws(ws, "get_login_info", timeout=timeout)
            ok = isinstance(info, dict) and info.get("status") == "ok"
            data = (info.get("data") if isinstance(info, dict) else None) or {}
            status_good = None
            status_online = None
            try:
                st = await _onebot_call_over_ws(ws, "get_status", timeout=min(2.5, float(timeout)))
                if isinstance(st, dict) and st.get("status") == "ok":
                    sd = st.get("data") or {}
                    status_good = sd.get("good")
                    status_online = sd.get("online")
            except Exception:
                pass
            uid = str(data.get("user_id") or "")
            online = bool(ok and uid)
            if status_online is False:
                online = False
            app_name = ""
            app_version = ""
            protocol_version = ""
            try:
                ver = await _onebot_call_over_ws(ws, "get_version_info", timeout=min(2.0, float(timeout)))
                if isinstance(ver, dict) and ver.get("status") == "ok":
                    vd = ver.get("data") or {}
                    app_name = str(vd.get("app_name") or "")
                    app_version = str(vd.get("app_version") or "")
                    protocol_version = str(vd.get("protocol_version") or "")
            except Exception:
                pass
            return {
                "ok": bool(ok),
                "online": online,
                "user_id": uid,
                "nickname": str(data.get("nickname") or ""),
                "good": status_good,
                "app_name": app_name,
                "app_version": app_version,
                "protocol_version": protocol_version,
                "host": cfg["host"],
                "port": cfg["port"],
                "endpoint": cfg["redacted_url"],
                "backend_mode": cfg["backend_mode"],
                "backend_name": cfg["backend_name"],
                "retcode": info.get("retcode") if isinstance(info, dict) else None,
            }

    try:
        return asyncio.run(_go())
    except Exception as exc:
        return {
            "ok": False,
            "online": False,
            "user_id": "",
            "nickname": "",
            "good": None,
            "app_name": "",
            "app_version": "",
            "protocol_version": "",
            "host": cfg["host"],
            "port": cfg["port"],
            "endpoint": cfg["redacted_url"],
            "backend_mode": cfg["backend_mode"],
            "backend_name": cfg["backend_name"],
            "error": type(exc).__name__,
        }
