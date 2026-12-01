#!/usr/bin/env python3
"""QQ 登录探针 —— 专门盯「掉线」这件事。

为什么单独写一个：
  掉线原因有五六种，日志里又混在一起。每次都要人工翻 docker logs 很蠢，
  而且事后查不出「到底几点掉的、掉了多久、为什么掉」。

这个脚本每分钟跑一次，做四件事：
  ① 记录当前状态（在线/离线/待扫码 + 持续多久）
  ② 采集掉线证据（KickedOffLine 原因、Chromium 崩溃、shm 用量）
  ③ 状态变化时写事件日志（掉线/恢复各一条，带原因）
  ④ 异常时推邮件（复用 watchdog 的通道）

数据落在 data/probe/ 下：
  state.json   当前状态快照
  events.jsonl 事件流水（掉线/恢复/崩溃，一行一条，永不覆盖）
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

# 自己加载 config.env（同 watchdog 的理由：systemd 定时器只传 DATA_DIR，
# BOT_QQ_UID 这类键不自己读就永远为空——检测静默失效比误报更难发现）。
# 必须在下面 DATA/STATE 等 import 期求值的常量之前执行。
def _load_env_files():
    for cand in ("/opt/qqbot/config.env",
                 str(Path(__file__).parent.parent / "config.env"),
                 "./config.env"):
        try:
            if not os.path.isfile(cand):
                continue
            with open(cand, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, _, v = line.partition("=")
                    k, v = k.strip(), v.strip()
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                        v = v[1:-1]
                    if k:
                        os.environ.setdefault(k, v)
            break
        except Exception:
            pass


_load_env_files()

DATA = Path(os.getenv("DATA_DIR", "/opt/qqbot/data"))
PROBE_DIR = DATA / "probe"
STATE = PROBE_DIR / "state.json"
EVENTS = PROBE_DIR / "events.jsonl"
CONTAINER = os.getenv("NAPCAT_CONTAINER", "napcat")

# 展示时效：面板只给近 72 小时内的事件。账本 events.jsonl 是流水永不删，
# 但误报（例如容器升级触发的 recreated）不该无限期赖在「最近事件」里。
RECENT_WINDOW_SECONDS = 72 * 3600


def _env(k, d=""):
    return os.getenv(k, d).strip()


def _sh(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True,
                           text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception:
        return ""


def _load_events(n=200):
    if not EVENTS.is_file():
        return []
    out = []
    try:
        with open(EVENTS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    return out[-n:]


def _push(ev):
    try:
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _load_state():
    try:
        if STATE.is_file():
            return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_state(st):
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    except Exception:
        pass


def _log_tail(kb=400):
    """取容器日志尾部。窗口要够大，跨过多次重启才看得到完整原因。"""
    out = _sh("docker logs --tail 3000 %s 2>&1" % CONTAINER, timeout=40)
    # 去掉 ANSI 颜色
    out = re.sub(r"\x1b\[[0-9;]*m", "", out)
    return out


def _onebot_login_info(timeout=5):
    """直接问 OneBot：你是谁。这是唯一可靠的登录证据（支持任意标准 OneBot v11 端点与 Token）。"""
    import onebot_transport
    r = onebot_transport.probe_onebot_ws(timeout=timeout)
    if r.get("ok"):
        return {
            "ok": True,
            "user_id": str(r.get("user_id") or ""),
            "nickname": str(r.get("nickname") or ""),
        }
    out = {"ok": False}
    if r.get("retcode") is not None:
        out["retcode"] = r.get("retcode")
    if r.get("error"):
        out["error"] = r.get("error")
    return out


def classify_kick(reason):
    """把 QQ 的掉线原话归类成可操作的原因。

    这几种在日志里长得差不多，但处置完全不同：
      · 另一台终端登录  → 别的地方登了同一个号（本地QQ/手机），要人工停掉
      · 登录已失效      → 会话过期或风控，等一会儿扫码即可
      · 账号异常/冻结    → 需要去 QQ 安全中心处理
    """
    r = str(reason or "")
    if "另一台终端" in r or "另一台设备" in r:
        return ("kicked_elsewhere",
                "同一个 QQ 号在别的设备登录了（可能是你本地/手机上的 QQ），把云端挤下线")
    if "登录已失效" in r or "身份已失效" in r:
        return ("session_expired", "登录会话失效（多半是频繁重登触发的风控）")
    if "冻结" in r or "异常" in r:
        return ("account_locked", "账号被风控/冻结，需要去 QQ 安全中心解封")
    if r:
        return ("kicked_other", "被服务器踢下线：" + r[:40])
    return ("unknown", "没有明确的掉线记录")


def _native_desktop_status():
    """Read local bot_status.json for ONEBOT_BACKEND_MODE=native without touching Docker or TCP."""
    from datetime import datetime, timezone
    st_path = Path(os.getenv("CEYLAN_BOT_STATUS_FILE") or (Path(os.getenv("DATA_DIR", str(DATA))) / "bot_status.json"))
    try:
        if not st_path.is_file():
            return False, {}
        status = json.loads(st_path.read_text(encoding="utf-8")) or {}
        transport = status.get("transport") or {}
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(status["received_at"])).total_seconds()
        online = (0 <= age < 120 and transport.get("mode") == "native" and transport.get("online") is True)
        desktop = transport.get("desktop") if isinstance(transport.get("desktop"), dict) else {}
        return bool(online), dict(desktop)
    except Exception:
        return False, {}


def check():
    import onebot_transport
    tcfg = onebot_transport.load_config()
    mode = tcfg["backend_mode"]
    st = _load_state()
    now = time.time()

    res = {
        "ts": now,
        "ts_text": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "container": "",
        "container_id": "",
        "container_recreated": False,
        "backend_mode": mode,
        "backend_name": tcfg["backend_name"],
        "endpoint": tcfg["redacted_url"],
        "online": False,
        "state": "unknown",
        "reason": "",
        "last_online_ts": st.get("last_online_ts") or 0,
        "offline_since": st.get("offline_since") or 0,
        "shm_pct": 0.0,
        "shm_used": "",
        "crashes": 0,
        "kicks": [],
        "ws_ok": False,
        "extra_accounts": [],
    }

    if mode == "native":
        online, desktop = _native_desktop_status()
        res["container"] = "native-desktop"
        res["onebot_ok"] = online
        res["ws_ok"] = online
        res["online"] = online
        res["state"] = "online" if online else "offline"
        res["desktop"] = desktop
        if online:
            res["last_online_ts"] = now
            res["offline_since"] = 0
        elif not res["offline_since"]:
            res["offline_since"] = now
    else:
        has_container = False
        if mode != "onebot":
            c_stat = _sh("docker inspect -f '{{.State.Status}}' %s 2>/dev/null" % CONTAINER).strip()
            if c_stat:
                has_container = True
                res["container"] = c_stat
                try:
                    cid = _sh("docker inspect -f '{{.Id}}' %s 2>/dev/null" % CONTAINER).strip()[:12]
                    res["container_id"] = cid
                    prev_cid = str(st.get("container_id") or "")
                    if prev_cid and cid and prev_cid != cid:
                        res["container_recreated"] = True
                        _push({"ts": now, "type": "recreated",
                               "text": time.strftime("%H:%M:%S", time.localtime(now)),
                               "reason": "容器被重建（%s → %s），快速登录会失效，需重新扫码"
                                         % (prev_cid, cid)})
                except Exception:
                    pass
        if not has_container:
            res["container"] = "external-onebot" if mode == "onebot" else "standalone"

        log = _log_tail() if has_container else ""

        # ② 登录判定：优先问 OneBot（协议层统一探活）
        _qb = _onebot_login_info()
        res["onebot_ok"] = bool(_qb.get("ok"))
        res["onebot_uid"] = _qb.get("user_id") or ""
        res["onebot_nick"] = _qb.get("nickname") or ""

        # ③ 从容器日志补充掉线原因（仅当本地存在容器时）
        def _last_pos(pattern):
            m = None
            for mm in re.finditer(pattern, log):
                m = mm
            return m

        p_open = _last_pos(r"Adapter opened[^\n]*") if log else None
        p_off = _last_pos(r"账号状态变更为离线") if log else None
        p_qr = _last_pos(r"二维码已保存") if log else None
        p_kick = _last_pos(r"KickedOffLine\] \[下线通知\] ([^\n]+)") if log else None

        if res.get("onebot_ok"):
            res["online"] = True
            res["state"] = "online"
            res["last_online_ts"] = now
            res["offline_since"] = 0
        else:
            if p_qr and (not p_off or p_qr.start() > p_off.start()):
                res["state"] = "waiting_scan"
            elif p_off:
                res["state"] = "offline"
            else:
                res["state"] = "offline"
            if not res["offline_since"]:
                res["offline_since"] = now

        if p_kick:
            res["reason"] = p_kick.group(1).strip()[:80]
            _code, _desc = classify_kick(res["reason"])
            res["reason_code"] = _code
            res["reason_desc"] = _desc
        kick_rows = []
        if log:
            for m in re.finditer(
                    r"(\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})[^\n]*KickedOffLine\] \[下线通知\] ([^\n]+)", log):
                _ts, _txt, _reason = m.group(1), m.group(2), m.group(3)
                _code, _ = classify_kick(_reason)
                kick_rows.append({"date": _ts, "time": _txt, "reason": _reason.strip()[:80],
                                  "code": _code})
        res["kick_history"] = kick_rows[-12:]
        res["kicks"] = [k["reason"] for k in kick_rows[-3:]]

        _now_hm = None
        try:
            import datetime as _dt
            _now_hm = _dt.datetime.now().strftime("%H:%M:%S")
        except Exception:
            pass
        res["kicks_last_hour"] = 0
        if kick_rows and _now_hm:
            _latest = kick_rows[-1]
            try:
                _t0 = _dt.datetime.strptime(_latest["time"], "%H:%M:%S")
                _cnt = 0
                for k in kick_rows:
                    _t = _dt.datetime.strptime(k["time"], "%H:%M:%S")
                    if (_t0 - _t).total_seconds() <= 3600:
                        _cnt += 1
                res["kicks_last_hour"] = _cnt
            except Exception:
                pass

        if has_container:
            _last_ok = None
            for _m in re.finditer(r"Adapter opened|适配器初始化完成", log):
                _last_ok = _m
            _seg = log[_last_ok.start():] if _last_ok else log
            res["crashes"] = len(re.findall(r"Network service crashed", _seg))
            res["crashes_total"] = len(re.findall(r"Network service crashed", log))

            du = _sh("docker exec %s df -k /dev/shm 2>/dev/null | tail -1" % CONTAINER)
            parts = du.split()
            if len(parts) >= 4:
                try:
                    used_pct = int(parts[4].rstrip("%")) if len(parts) > 4 else 0
                except Exception:
                    used_pct = 0
                res["shm_pct"] = used_pct
                res["shm_used"] = "%s / %s (%s)" % (parts[2], parts[1], parts[4] if len(parts) > 4 else "")

            cfg = _sh("ls /app/napcat/config/ 2>/dev/null; ls /opt/napcat/config/ 2>/dev/null")
            uins = set(re.findall(r"napcat_(\d{6,12})\.json", cfg))
            _bot_uid = os.getenv("BOT_QQ_UID", "").strip()
            extra = [u for u in uins if u != _bot_uid] if _bot_uid else []
            res["extra_accounts"] = sorted(extra)

        # ⑥ 通用 WS 端点可达性（支持任意 ONEBOT_WS 主机/端口）
        res["ws_ok"] = bool(onebot_transport.tcp_endpoint_open(tcfg["ws_url"], timeout=2.0))
        if res["online"] and not res["ws_ok"]:
            res["state"] = "online_no_ws"

    # ── 状态变化 → 写事件 ──
    prev = st.get("state") or "unknown"
    if res["state"] != prev:
        if res["state"] == "online" and prev != "online":
            down_sec = int(now - (st.get("offline_since") or now)) if st.get("offline_since") else 0
            _push({"ts": now, "type": "recover",
                   "down_seconds": down_sec,
                   "text": time.strftime("%H:%M:%S", time.localtime(now)),
                   "reason": res["reason"]})
            res["offline_since"] = 0
        elif res["state"] in ("offline", "waiting_scan") and prev == "online":
            _push({"ts": now, "type": "offline",
                   "text": time.strftime("%H:%M:%S", time.localtime(now)),
                   "reason": res["reason"] or "(未知，无 KickedOffLine 记录)",
                   "crashes": res["crashes"]})
            res["offline_since"] = now
        st_base = dict(res)
        st_base["prev_state"] = res["state"]
        _save_state(st_base)
    else:
        _save_state(res)

    return res


def _session_stats(events):
    """从事件流算出每次会话活了多久。

    被踢的规律只有「登录多久后被踢」这个数才看得出来——
    光看次数分不清是随机风控还是有固定周期。
    """
    sessions = []
    up_at = None
    for e in events or []:
        if e.get("type") == "recover":
            up_at = float(e.get("ts") or 0)
        elif e.get("type") == "offline" and up_at:
            sessions.append(round(float(e.get("ts") or 0) - up_at))
            up_at = None
    current = round(time.time() - up_at) if up_at else 0
    return {"sessions": sessions[-10:], "current_seconds": current}


def status():
    st = _load_state()
    _cut = time.time() - RECENT_WINDOW_SECONDS
    ev = [e for e in _load_events(200) if float(e.get("ts") or 0) >= _cut]
    offline_sec = 0
    if st.get("state") in ("offline", "waiting_scan") and st.get("offline_since"):
        offline_sec = int(time.time() - float(st["offline_since"]))
    _ss = _session_stats(_load_events(200))
    return {
        "state": st.get("state", "unknown"),
        "online": bool(st.get("online")),
        "reason": st.get("reason") or "",
        "offline_seconds": offline_sec,
        "shm_pct": st.get("shm_pct"),
        "shm_used": st.get("shm_used"),
        "crashes": st.get("crashes") or 0,
        "crashes_total": st.get("crashes_total") or 0,
        "kick_history": st.get("kick_history") or [],
        "kicks_last_hour": st.get("kicks_last_hour") or 0,
        "sessions_seconds": _ss["sessions"],
        "current_seconds": _ss["current_seconds"],
        "ws_ok": st.get("ws_ok"),
        "extra_accounts": st.get("extra_accounts") or [],
        "container_id": st.get("container_id") or "",
        "onebot_uid": st.get("onebot_uid") or "",
        "onebot_nick": st.get("onebot_nick") or "",
        "container_recreated": bool(st.get("container_recreated")),
        "events": ev[-10:],
        "checked_at": st.get("ts_text"),
    }


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    else:
        r = check()
        print(json.dumps(r, ensure_ascii=False, indent=1))
