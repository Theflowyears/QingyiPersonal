"""Shared zero-dependency utilities for Qingyi 3-node HA & disaster recovery."""
import hashlib
import hmac
import json
import os
import secrets
import smtplib
import socket
import sqlite3
import ssl
import struct
import time
import urllib.error
import urllib.request
import zlib
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

DEFAULT_HA_ENV = "/opt/qingyi-ha/ha.env"


def load_env_file(path):
    """Parse KEY=VALUE pairs from an env file without mutating os.environ."""
    out = {}
    if not path or not os.path.isfile(path):
        return out
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                    v = v[1:-1]
                if k:
                    out[k] = v
    except Exception:
        pass
    return out


def get_cfg(key, default="", *, env_path=None):
    """Resolve configuration dynamically at call time (os.environ overrides env file)."""
    val = os.getenv(key)
    if val is not None and str(val).strip() != "":
        return str(val).strip()
    path = env_path or os.getenv("HA_ENV_FILE", DEFAULT_HA_ENV)
    loaded = load_env_file(path)
    val = loaded.get(key)
    if val is not None and str(val).strip() != "":
        return str(val).strip()
    return str(default)


def read_json(path, default=None):
    """Read JSON safely, returning default when missing or invalid."""
    if not path or not os.path.isfile(path):
        return {} if default is None else default
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data
    except Exception:
        return {} if default is None else default


def write_json_atomic(path, data, mode=0o600):
    """Atomically write JSON with fsync + replace."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), int(time.time() * 1000) % 100000)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, mode)
        except Exception:
            pass
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except Exception:
            pass
        return False


def parse_bool(value, default=False):
    """Parse boolean values safely without falling into bool('false') == True."""
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return bool(default)


def _canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sign_payload(secret, payload, *, ts=None, nonce=None, sender=None):
    """Wrap payload in an HMAC-SHA256 authenticated envelope with replay nonce."""
    sec = str(secret or "").encode("utf-8")
    if not sec:
        raise ValueError("HA shared secret is required for signing")
    stamp = int(round(float(ts if ts is not None else time.time())))
    tok = str(nonce) if nonce is not None else secrets.token_hex(8)
    sender_s = str(sender or "").strip()
    body = _canonical_json(payload)
    msg = ("%d.%s.%s.%s" % (stamp, sender_s, tok, body)).encode("utf-8")
    sig = hmac.new(sec, msg, hashlib.sha256).hexdigest()
    env = {"ts": stamp, "nonce": tok, "payload": payload, "sig": sig}
    if sender_s:
        env["sender"] = sender_s
    return env


def verify_payload(secret, envelope, *, max_skew=90, now=None, nonce_cache=None, expected_sender=None):
    """Verify HMAC signature, timestamp freshness, optional sender & nonce replay. Returns (ok, reason)."""
    sec = str(secret or "").encode("utf-8")
    if not sec:
        return False, "missing_secret"
    if not isinstance(envelope, dict):
        return False, "invalid_envelope"
    if "ts" not in envelope or "payload" not in envelope or "sig" not in envelope:
        return False, "missing_fields"
    try:
        stamp = int(envelope["ts"])
    except (TypeError, ValueError):
        return False, "bad_ts"
    cur = int(round(float(now if now is not None else time.time())))
    if abs(cur - stamp) > int(max_skew):
        return False, "stale_ts"
    sender_s = str(envelope.get("sender") or "").strip()
    if expected_sender is not None and sender_s and sender_s != str(expected_sender).strip():
        return False, "sender_mismatch"
    sig = str(envelope.get("sig") or "").strip().lower()
    body = _canonical_json(envelope["payload"])
    if "nonce" in envelope or "sender" in envelope:
        tok = str(envelope.get("nonce") or "")
        signed_str = "%d.%s.%s.%s" % (stamp, sender_s, tok, body)
    else:
        signed_str = "%d.%s" % (stamp, body)
    expected = hmac.new(sec, signed_str.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False, "bad_sig"
    if nonce_cache is not None and "nonce" in envelope:
        tok = str(envelope.get("nonce") or "").strip()
        if not tok:
            return False, "missing_nonce"
        ttl = int(max_skew) + 30
        stale_keys = [k for k, seen_at in list(nonce_cache.items()) if (cur - int(seen_at)) > ttl]
        for k in stale_keys:
            nonce_cache.pop(k, None)
        cache_key = f"{sender_s}:{tok}" if sender_s else tok
        if cache_key in nonce_cache:
            return False, "replayed_nonce"
        nonce_cache[cache_key] = cur
    return True, "ok"


def mask_email(addr):
    s = str(addr or "").strip()
    if "@" not in s:
        return s[:2] + "***" if s else ""
    user, dom = s.split("@", 1)
    return (user[:2] + "***@" + dom) if len(user) > 2 else ("***@" + dom)


def sample_qr_png(size=120):
    """Build a valid high-contrast sample PNG (stdlib only) for drill/test emails."""
    width = max(32, int(size))
    height = width
    cell = max(4, width // 12)
    rows = []
    for y in range(height):
        row = bytearray([0])  # PNG filter type 0
        cy = y // cell
        for x in range(width):
            cx = x // cell
            border = cx in (0, 11) or cy in (0, 11)
            finder = (cx < 4 and cy < 4) or (cx >= 8 and cy < 4) or (cx < 4 and cy >= 8)
            pattern = ((cx * 7 + cy * 13) % 3 == 0) and not border
            dark = finder or (not border and pattern)
            val = 16 if dark else 248
            row.extend((val, val, val))
        rows.append(bytes(row))

    def _chunk(tag, payload):
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), 6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def send_ha_email(smtp_cfg, subject, text_body, *, html_body="", attachments=(), dry_run=False):
    """Send an HA alert or QR-scan reminder email (supports inline CID + PNG attachment)."""
    cfg = dict(smtp_cfg or {})
    to = str(cfg.get("to") or cfg.get("WATCHDOG_EMAIL_TO") or "").strip()
    host = str(cfg.get("host") or cfg.get("WATCHDOG_SMTP_HOST") or "").strip()
    user = str(cfg.get("user") or cfg.get("WATCHDOG_SMTP_USER") or "").strip()
    pwd = str(cfg.get("password") or cfg.get("pass") or cfg.get("WATCHDOG_SMTP_PASS") or "").strip()
    try:
        port = int(cfg.get("port") or cfg.get("WATCHDOG_SMTP_PORT") or 465)
    except (TypeError, ValueError):
        port = 465

    if not (to and host and user and (pwd or dry_run)):
        return {"ok": False, "dry_run": bool(dry_run), "recipient": mask_email(to), "error": "incomplete_smtp_config"}

    root = MIMEMultipart("mixed")
    root["Subject"] = str(subject or "Qingyi HA Alert")
    root["From"] = user
    root["To"] = to

    related = MIMEMultipart("related")
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(str(text_body or ""), "plain", "utf-8"))
    if html_body:
        alt.attach(MIMEText(str(html_body), "html", "utf-8"))
    related.attach(alt)

    for att in attachments or ():
        if not isinstance(att, dict):
            continue
        raw = att.get("data")
        if not raw:
            continue
        fname = str(att.get("filename") or "napcat_qr.png")
        subtype = str(att.get("subtype") or "png")
        cid = str(att.get("cid") or "").strip()
        if cid:
            inline_img = MIMEImage(raw, _subtype=subtype)
            inline_img.add_header("Content-ID", "<%s>" % cid)
            inline_img.add_header("Content-Disposition", "inline", filename=fname)
            related.attach(inline_img)
        attach_img = MIMEImage(raw, _subtype=subtype)
        attach_img.add_header("Content-Disposition", "attachment", filename=fname)
        root.attach(attach_img)

    root.attach(related)
    raw_bytes = root.as_bytes()
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "recipient": mask_email(to),
            "message_bytes": len(raw_bytes),
            "error": "",
        }

    try:
        if port == 465:
            srv = smtplib.SMTP_SSL(host, port, timeout=20)
        else:
            srv = smtplib.SMTP(host, port, timeout=20)
            srv.starttls()
        srv.login(user, pwd)
        srv.send_message(root)
        srv.quit()
        return {
            "ok": True,
            "dry_run": False,
            "recipient": mask_email(to),
            "message_bytes": len(raw_bytes),
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "dry_run": False,
            "recipient": mask_email(to),
            "message_bytes": len(raw_bytes),
            "error": "%s: %s" % (type(exc).__name__, str(exc)[:140]),
        }


def probe_https(url, *, timeout=8, insecure=False):
    """Probe an HTTP(S) endpoint. Only 2xx/3xx (including 302 login redirect) count healthy."""
    target = str(url or "").strip()
    if not target:
        return {"ok": False, "status": 0, "latency_ms": 0, "error": "empty_url"}
    t0 = time.monotonic()
    ctx = None
    if target.startswith("https://"):
        ctx = ssl._create_unverified_context() if insecure else ssl.create_default_context()
    req = urllib.request.Request(target, method="GET", headers={"User-Agent": "Qingyi-HA-Probe/1.0"})

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    handlers = [urllib.request.ProxyHandler({}), _NoRedirect()]
    if ctx is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=float(timeout)) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            healthy = 200 <= code < 400
            return {
                "ok": healthy,
                "status": code,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "error": "" if healthy else ("http_%d" % code),
            }
    except urllib.error.HTTPError as err:
        code = int(getattr(err, "code", 0) or 0)
        healthy = 200 <= code < 400
        return {
            "ok": healthy,
            "status": code,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": "" if healthy else ("http_%d" % code),
        }
    except Exception as exc:
        return {
            "ok": False,
            "status": 0,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": "%s: %s" % (type(exc).__name__, str(exc)[:120]),
        }


def tcp_check(host, port, timeout=3.0):
    try:
        with socket.create_connection((str(host), int(port)), timeout=float(timeout)):
            return True
    except OSError:
        return False


def check_sqlite_db(path):
    """Run PRAGMA quick_check against a SQLite file and return (ok, detail)."""
    if not os.path.isfile(path):
        return False, "missing"
    conn = None
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10.0)
        row = conn.execute("PRAGMA quick_check").fetchone()
        val = str(row[0] if row else "")
        return val.lower() == "ok", val or "empty"
    except Exception as exc:
        return False, "%s: %s" % (type(exc).__name__, str(exc)[:80])
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def merge_env_files(base_path, override_path, out_path):
    """Merge base env file with standby overrides and write atomically (0600)."""
    base = load_env_file(base_path)
    over = load_env_file(override_path)
    merged = dict(base)
    merged.update(over)
    lines = ["# Merged HA runtime config", ""]
    for k in sorted(merged.keys()):
        lines.append("%s=%s" % (k, merged[k]))
    parent = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(parent, exist_ok=True)
    tmp = "%s.%d.tmp" % (out_path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, out_path)
    return merged
