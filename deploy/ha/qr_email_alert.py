#!/usr/bin/env python3
"""US Standby QR-Login Monitor & Email Alerter (zero external dependencies)."""
import argparse
import base64
import glob
import json
import os
import secrets
import socket
import struct
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_common  # noqa: E402


def _smtp_cfg_from_env():
    return {
        "to": ha_common.get_cfg("WATCHDOG_EMAIL_TO", ""),
        "host": ha_common.get_cfg("WATCHDOG_SMTP_HOST", ""),
        "port": ha_common.get_cfg("WATCHDOG_SMTP_PORT", "465"),
        "user": ha_common.get_cfg("WATCHDOG_SMTP_USER", ""),
        "password": ha_common.get_cfg("WATCHDOG_SMTP_PASS", ""),
    }


def _ws_onebot_action(host, port, action, token="", timeout=5.0):
    """Minimal stdlib RFC6455 WebSocket OneBot action call (`get_login_info`)."""
    sock = socket.create_connection((host, int(port)), timeout=float(timeout))
    try:
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        lines = [
            "GET / HTTP/1.1",
            "Host: %s:%d" % (host, int(port)),
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: %s" % key,
            "Sec-WebSocket-Version: 13",
        ]
        if token:
            lines.append("Authorization: Bearer %s" % token)
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        sock.sendall(req)

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                return None
            buf += chunk
        hdr, rest = buf.split(b"\r\n\r\n", 1)
        if b"101" not in hdr.splitlines()[0]:
            return None

        echo = "ha_" + secrets.token_hex(4)
        payload = json.dumps({"action": action, "params": {}, "echo": echo}).encode("utf-8")
        mask = secrets.token_bytes(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        ln = len(payload)
        if ln < 126:
            frame = bytes([0x81, 0x80 | ln]) + mask + masked
        else:
            frame = bytes([0x81, 0x80 | 126]) + struct.pack(">H", ln) + mask + masked
        sock.sendall(frame)

        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            while len(rest) < 2:
                chunk = sock.recv(4096)
                if not chunk:
                    return None
                rest += chunk
            b1, b2 = rest[0], rest[1]
            opcode = b1 & 0x0F
            masked_in = bool(b2 & 0x80)
            plen = b2 & 0x7F
            idx = 2
            if plen == 126:
                while len(rest) < idx + 2:
                    rest += sock.recv(4096)
                plen = struct.unpack(">H", rest[idx:idx + 2])[0]
                idx += 2
            elif plen == 127:
                while len(rest) < idx + 8:
                    rest += sock.recv(4096)
                plen = struct.unpack(">Q", rest[idx:idx + 8])[0]
                idx += 8
            if masked_in:
                idx += 4
            while len(rest) < idx + plen:
                chunk = sock.recv(8192)
                if not chunk:
                    return None
                rest += chunk
            data = rest[idx:idx + plen]
            rest = rest[idx + plen:]
            if opcode == 0x8:
                return None
            if opcode == 0x9:
                continue
            if opcode == 0x1:
                try:
                    msg = json.loads(data.decode("utf-8", errors="replace"))
                    if msg.get("echo") == echo:
                        return msg
                except Exception:
                    continue
        return None
    except Exception:
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def check_qq_online():
    """Return (online: bool, uid: str, nick: str)."""
    token = ha_common.get_cfg("ONEBOT_ACCESS_TOKEN", "")
    if not ha_common.tcp_check("127.0.0.1", 3001, timeout=2.0):
        return False, "", ""
    res = _ws_onebot_action("127.0.0.1", 3001, "get_login_info", token=token, timeout=5.0)
    if isinstance(res, dict) and res.get("retcode") == 0:
        d = res.get("data") or {}
        uid = str(d.get("user_id") or "")
        nick = str(d.get("nickname") or "")
        if uid and uid != "0":
            return True, uid, nick
    return False, "", ""


def _read_webui_token():
    for p in ("/opt/napcat/config/webui.json", "/opt/napcat/qq/webui.json"):
        if os.path.isfile(p):
            try:
                d = json.load(open(p, encoding="utf-8"))
                tok = str(d.get("token") or "").strip()
                if tok:
                    return tok
            except Exception:
                pass
    return ha_common.get_cfg("NAPCAT_WEBUI_TOKEN", "")


def capture_qr_png():
    """Best-effort capture of NapCat QQ login QR PNG bytes."""
    # 1) Try NapCat WebUI HTTP API on 127.0.0.1:6099
    if ha_common.tcp_check("127.0.0.1", 6099, timeout=2.0):
        tok = _read_webui_token()
        headers = {"Content-Type": "application/json"}
        if tok:
            headers["Authorization"] = "Bearer " + tok
        for ep in ("/api/QQLogin/GetQQLoginQrcode", "/api/QQLogin/RefreshQRcode"):
            try:
                req = urllib.request.Request(
                    "http://127.0.0.1:6099" + ep,
                    data=b"{}",
                    method="POST",
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    raw = resp.read()
                    if raw.startswith(b"\x89PNG"):
                        return raw
                    obj = json.loads(raw.decode("utf-8", errors="replace"))
                    qurl = ""
                    if isinstance(obj, dict):
                        data = obj.get("data")
                        if isinstance(data, dict):
                            qurl = str(data.get("qrcode") or data.get("qrCode") or data.get("png") or "")
                        elif isinstance(data, str):
                            qurl = data
                    if qurl.startswith("data:image/png;base64,"):
                        return base64.b64decode(qurl.split(",", 1)[1])
            except Exception:
                continue

    # 2) Fallback: scan recent QR PNG files produced by NapCat or saved into bot data dir
    candidates = [
        "/opt/qqbot/data/napcat_qr.png",
        "/opt/napcat/qq/qrcode.png",
        "/opt/napcat/config/qrcode.png",
    ]
    candidates.extend(glob.glob("/opt/napcat/qq/**/*qr*.png", recursive=True))
    candidates.extend(glob.glob("/opt/napcat/config/**/*qr*.png", recursive=True))
    now = time.time()
    best_path = ""
    best_mtime = 0.0
    for p in candidates:
        if os.path.isfile(p):
            st = os.stat(p)
            if (now - st.st_mtime) <= 600 and st.st_size > 100 and st.st_mtime > best_mtime:
                best_path = p
                best_mtime = st.st_mtime
    if best_path:
        try:
            with open(best_path, "rb") as f:
                raw = f.read()
            if raw.startswith(b"\x89PNG"):
                return raw
        except Exception:
            pass
    return b""


def send_qr_alert_email(*, reason="", rpo_text="", standby_url="", test_mode=False, dry_run=False):
    """Send QR re-scan reminder email (with inline & attached PNG if available)."""
    smtp_cfg = _smtp_cfg_from_env()
    standby_url = standby_url or ha_common.get_cfg("STANDBY_WEB_URL", "https://<US_HOST>:9443/admin/login")
    qr_png = ha_common.sample_qr_png() if test_mode else capture_qr_png()
    prefix = "[演练/模拟测试] " if test_mode else ""
    if test_mode:
        subject = "%s[Qingyi HA] 故障切换扫码提醒链路演练（测试二维码）" % prefix
    elif qr_png:
        subject = "[Qingyi HA] 清漪已切至美机运行，请扫码恢复 QQ 在线（附二维码）"
    else:
        subject = "[Qingyi HA] 清漪已切至美机运行，请登录美机面板扫码恢复 QQ 在线"

    note_qr = (
        "请用手机 QQ 扫描邮件内嵌/附件中的二维码图片（若超时失效，可随时打开备用管理台「NapCat 扫码登录」刷新）。"
        if qr_png
        else "当前容器尚未吐出静态二维码 PNG，请直接打开下方备用管理台进入「NapCat 扫码登录」查看实时二维码。"
    )
    text_body = (
        "%s清漪已自动切换至美国硅谷备用机运行：\n"
        "- 切换原因: %s\n"
        "- 备份数据状态: %s\n"
        "- Web/PWA 独立直连频道: 已在线可用 -> %s （路径 /chat）\n"
        "- NapCat WebUI（需通过 SSH 隧道映射 127.0.0.1:6099 或通过管理台刷新）\n\n"
        "%s\n"
        % (prefix, reason or "港机主节点失联", rpo_text or "已通过 PRAGMA quick_check", standby_url, note_qr)
    )
    img_html = (
        '<p><strong>QQ 登录二维码：</strong></p>'
        '<p><img src="cid:qr_png" alt="NapCat QR" style="max-width:240px;border:1px solid #334155;padding:6px;background:#fff;"></p>'
        if qr_png
        else "<p>请访问备用管理台的扫码卡片刷新并扫描最新登录二维码。</p>"
    )
    html_body = (
        "<html><body style='font-family:sans-serif;line-height:1.6;color:#0f172a'>"
        "<h3>%s清漪已切换至美机备用节点运行</h3>"
        "<ul>"
        "<li><b>切换原因：</b>%s</li>"
        "<li><b>数据验证：</b>%s</li>"
        "<li><b>直连频道与管理台：</b><a href='%s'>%s</a>（Web/PWA 直连已先行上线）</li>"
        "</ul>"
        "%s"
        "<p style='color:#475569;font-size:13px'>%s</p>"
        "</body></html>"
        % (prefix, reason or "港机主节点失联", rpo_text or "SQLite 校验通过", standby_url, standby_url, img_html, note_qr)
    )
    attachments = []
    if qr_png:
        fname = "napcat_qr_sample.png" if test_mode else "napcat_qr.png"
        attachments.append({"filename": fname, "data": qr_png, "subtype": "png", "cid": "qr_png"})

    return ha_common.send_ha_email(
        smtp_cfg,
        subject,
        text_body,
        html_body=html_body,
        attachments=attachments,
        dry_run=dry_run,
    )


def watch_and_notify(reason="", rpo_text="", timeout_sec=2400):
    """Wait briefly after US startup; if QQ isn't online, send rate-limited QR email reminders."""
    time.sleep(20.0)
    standby_url = ha_common.get_cfg("STANDBY_WEB_URL", "")
    smtp_cfg = _smtp_cfg_from_env()
    sent_count = 0
    last_sent = 0.0
    deadline = time.monotonic() + float(timeout_sec)

    while time.monotonic() < deadline:
        online, uid, nick = check_qq_online()
        if online:
            if sent_count > 0:
                ha_common.send_ha_email(
                    smtp_cfg,
                    "[Qingyi HA] 美机 QQ 扫码成功并已恢复在线（%s）" % uid,
                    "清漪备用节点 QQ 账号 %s（%s）已登录上线，全功能恢复正常。\n管理台：%s"
                    % (uid, nick, standby_url),
                )
            print("[扫码提醒] QQ 已在线 (%s %s)" % (uid, nick), flush=True)
            return True

        now = time.monotonic()
        if sent_count == 0 or (sent_count < 3 and (now - last_sent) >= 600.0):
            res = send_qr_alert_email(reason=reason, rpo_text=rpo_text, standby_url=standby_url)
            sent_count += 1
            last_sent = now
            print("[扫码提醒] 已发第 %d 封提醒邮件 ok=%s err=%s"
                  % (sent_count, res.get("ok"), res.get("error")), flush=True)
        time.sleep(15.0)
    return False


def main():
    parser = argparse.ArgumentParser(description="Qingyi Standby QR Login Email Alerter")
    parser.add_argument("--reason", default="")
    parser.add_argument("--rpo", default="")
    parser.add_argument("--test-email", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.test_email or args.dry_run:
        res = send_qr_alert_email(
            reason=args.reason or "非破坏性三节点故障切换演练（未中断香港主节点）",
            rpo_text=args.rpo or "全量 SQLite PRAGMA quick_check=ok",
            test_mode=True,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    ok = watch_and_notify(reason=args.reason, rpo_text=args.rpo)
    return 0 if ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
