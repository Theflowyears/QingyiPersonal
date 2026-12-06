from flask import (
    Flask,
    jsonify,
    request,
    session,
    redirect,
    url_for,
    render_template_string,
    Response,
)
from functools import wraps
from werkzeug.security import check_password_hash
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import sqlite3
import psutil
import threading
import time
import os
import csv
import gzip
import hashlib
import hmac
import io
import re
import sys
from urllib.parse import urlsplit
from admin_skin import WEB_ROOT, DASHBOARD_TEMPLATE_PATH, asset_version, dashboard_page
from project_config import SITE_DISPLAY_NAME, SITE_TAGLINE, BOT_DISPLAY_NAME, BOT_NODE_LABEL
import visit_log
from client_user_agent import parse_client_ua

# Website workers may start with website/ as their working directory.
sys.path.append(str(WEB_ROOT.parent))


app = Flask(__name__)

app.secret_key = os.environ["CEYLAN_SECRET_KEY"]

app.config.update(
    SESSION_COOKIE_SECURE=(os.environ.get("FORCE_SECURE_COOKIES", "0") == "1"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    PERMANENT_SESSION_LIFETIME=1800,
    MAX_CONTENT_LENGTH=int(os.environ.get("WEB_MAX_UPLOAD_BYTES", str(16 * 1024 * 1024))),
)


DB_PATH = os.environ.get("CEYLAN_DB_PATH", "./data/visitors.db")

ADMIN_USER = os.environ.get(
    "CEYLAN_ADMIN_USER",
    "ceylan"
)

ADMIN_HASH = os.environ["CEYLAN_ADMIN_HASH"]

# 观察员：独立凭据，只读。没配这两个键时观察员登录不存在，admin 行为不变。
OBSERVER_USER = os.environ.get("CEYLAN_OBSERVER_USER", "").strip()
OBSERVER_HASH = os.environ.get("CEYLAN_OBSERVER_HASH", "")

RETENTION_DAYS = 30

LOGIN_FAILURES = {}
_STATUS_LOCK = threading.Lock()
_STATUS_CACHE = {"ts": 0.0, "data": None, "refreshing": False}
_STATUS_TTL = 10.0
try:
    psutil.cpu_percent(interval=None)
except Exception:
    pass
_PUBLIC_RATE_LOCK = threading.Lock()
_PUBLIC_RATE = {}


def _allow_public_write(ip, limit=60, window=60.0):
    now = time.monotonic()
    key = str(ip or "-")
    with _PUBLIC_RATE_LOCK:
        hits = [t for t in _PUBLIC_RATE.get(key, ()) if now - t < window]
        if len(hits) >= limit:
            _PUBLIC_RATE[key] = hits
            return False
        hits.append(now)
        _PUBLIC_RATE[key] = hits
        if len(_PUBLIC_RATE) > 2048:
            for k in list(_PUBLIC_RATE)[:512]:
                if k != key:
                    _PUBLIC_RATE.pop(k, None)
        return True


def _csv_safe(value):
    if value is None or isinstance(value, (int, float)):
        return value
    s = str(value)
    if s.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + s
    return s


def db():
    conn = sqlite3.connect(DB_PATH, timeout=8)
    conn.row_factory = sqlite3.Row
    for pragma in ("PRAGMA busy_timeout=8000", "PRAGMA synchronous=NORMAL"):
        try:
            conn.execute(pragma)
        except sqlite3.Error:
            pass
    return conn


def init_db():
    conn = db()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass

    conn.execute("""
    CREATE TABLE IF NOT EXISTS visits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,

        visit_id TEXT UNIQUE,

        ts TEXT NOT NULL,

        ip TEXT,
        country TEXT,
        colo TEXT,
        http_proto TEXT,
        tls TEXT,
        warp TEXT,

        path TEXT,
        referrer TEXT,

        ua TEXT,
        language TEXT,
        timezone TEXT,
        screen TEXT,
        viewport TEXT,
        platform TEXT,

        lat REAL,
        lon REAL,
        accuracy REAL,
        address TEXT,

        location_shared INTEGER DEFAULT 0
    )
    """)

    conn.execute("""
    CREATE INDEX IF NOT EXISTS
    idx_visits_ts
    ON visits(ts)
    """)

    conn.execute("""
    CREATE INDEX IF NOT EXISTS
    idx_visits_ip
    ON visits(ip)
    """)

    # 按天的计数器，不参与保留期删除 —— 「累计访问」必须有个不会掉的东西兜着。
    conn.commit()
    visit_log.ensure_schema(conn)
    conn.commit()
    conn.close()


init_db()


def _trusted_proxies():
    extra = {x.strip() for x in os.getenv("TRUSTED_PROXY_IPS", "").split(",") if x.strip()}
    return {"127.0.0.1", "::1"} | extra


def real_ip():
    peer = (request.remote_addr or "").strip()
    if peer in _trusted_proxies():
        ip = request.headers.get("CF-Connecting-IP")
        if ip:
            return ip.strip()[:64]
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return (peer or "unknown")[:64]


def _visit_token(visit_id):
    secret = str(app.secret_key or "").encode("utf-8")
    return hmac.new(secret, ("visit:" + str(visit_id or "")).encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def clean(value, maximum):
    if value is None:
        return ""

    return str(value)[:maximum]


def cleanup_old_rows(conn):
    cutoff = (
        datetime.now(timezone.utc)
        -
        timedelta(days=RETENTION_DAYS)
    ).isoformat()

    conn.execute(
        "DELETE FROM visits WHERE ts < ?",
        (cutoff,)
    )


def _collect_status_payload():
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    try:
        swap = psutil.swap_memory()
    except Exception:
        swap = None
    try:
        cpu_count = psutil.cpu_count(logical=True) or 1
        load1, load5, load15 = psutil.getloadavg()
    except Exception:
        cpu_count, load1, load5, load15 = 1, 0.0, 0.0, 0.0

    net_sent = net_recv = 0
    try:
        io_stat = psutil.net_io_counters()
        net_sent, net_recv = int(io_stat.bytes_sent), int(io_stat.bytes_recv)
    except Exception:
        pass

    try:
        proc_count = len(psutil.pids())
    except Exception:
        proc_count = 0

    # 服务存活：napcat 是 docker 容器，不是 systemd 服务，得分开查
    svc = {"qqbot": False, "napcat": False}
    try:
        import subprocess as _sp
        _r = _sp.run(["systemctl", "is-active", "qqbot"],
                     capture_output=True, text=True, timeout=2)
        svc["qqbot"] = (_r.stdout or "").strip() == "active"
        _r = _sp.run(["docker", "inspect", "-f", "{{.State.Running}}", "napcat"],
                     capture_output=True, text=True, timeout=3)
        svc["napcat"] = (_r.stdout or "").strip().lower() == "true"
    except Exception:
        pass

    return {
        "cpu": round(psutil.cpu_percent(interval=None), 1),
        "cpu_count": cpu_count,
        "memory": round(memory.percent, 1),
        "mem_total_mb": int(memory.total / 1048576),
        "mem_used_mb": int((memory.total - memory.available) / 1048576),
        "disk": round(disk.percent, 1),
        "disk_total_gb": round(disk.total / 1073741824, 1),
        "disk_free_gb": round(disk.free / 1073741824, 1),
        "load": round(load1, 2),
        "load5": round(load5, 2),
        "load15": round(load15, 2),
        "swap_pct": round(swap.percent, 1) if swap else 0,
        "swap_used_mb": int(swap.used / 1048576) if swap else 0,
        "swap_total_mb": int(swap.total / 1048576) if swap else 0,
        "net_sent_mb": round(net_sent / 1048576, 1),
        "net_recv_mb": round(net_recv / 1048576, 1),
        "procs": proc_count,
        "services": svc,
        "uptime": int(time.time() - psutil.boot_time()),
    }


def _refresh_status_async():
    try:
        payload = _collect_status_payload()
        with _STATUS_LOCK:
            _STATUS_CACHE["ts"] = time.monotonic()
            _STATUS_CACHE["data"] = payload
    finally:
        with _STATUS_LOCK:
            _STATUS_CACHE["refreshing"] = False


@app.route("/api/status")
def status():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    now_m = time.monotonic()
    with _STATUS_LOCK:
        cached = _STATUS_CACHE["data"]
        age = now_m - _STATUS_CACHE["ts"]
        if cached is not None:
            if age >= _STATUS_TTL and not _STATUS_CACHE["refreshing"]:
                _STATUS_CACHE["refreshing"] = True
                threading.Thread(target=_refresh_status_async, daemon=True).start()
            return jsonify(cached)

    payload = _collect_status_payload()
    with _STATUS_LOCK:
        _STATUS_CACHE["ts"] = time.monotonic()
        _STATUS_CACHE["data"] = payload
    return jsonify(payload)


# 服务端自动记录访问：不依赖前端 beacon。
# 原来只有 POST /api/visit 会写库，但页面里没有那段 JS，导致 visitors.db 一直是空的。
# 哪些路径算「有人来逛网站」统一由 visit_log 说，口径只有一处。
_visit_recent = {}


def _auto_record_visit():
    try:
        path = request.path or "/"
        if not visit_log.is_visitor_path(path):
            return
        if request.method != "GET":
            return
        ip = real_ip() or "-"
        now_ts = time.time()
        # 同一 IP + 路径 60 秒内只记一次，避免刷新刷屏
        key = (ip, path)
        if now_ts - float(_visit_recent.get(key, 0)) < 60:
            return
        _visit_recent[key] = now_ts
        if len(_visit_recent) > 500:
            for k in list(_visit_recent)[:200]:
                _visit_recent.pop(k, None)

        conn = db()
        try:
            init_db()
            vid = "%s|%s|%d" % (ip, path[:40], int(now_ts // 60))
            now_iso = datetime.now(timezone.utc).isoformat()
            cur = conn.execute(
                "INSERT OR IGNORE INTO visits (visit_id, ts, ip, path, referrer, ua, language) "
                "VALUES (?,?,?,?,?,?,?)",
                (vid,
                 now_iso,
                 ip,
                 path[:200],
                 (request.headers.get("Referer") or "")[:200],
                 (request.headers.get("User-Agent") or "")[:300],
                 (request.headers.get("Accept-Language") or "")[:60]))
            # 计数器只认真正落库的那次：INSERT OR IGNORE 被 visit_id 挡掉时
            # rowcount=0，同一 IP 同一页 60 秒内的重复刷新不该再 +1。
            if cur.rowcount:
                visit_log.bump(conn, now_iso)
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


@app.before_request
def _hook_visit():
    _auto_record_visit()

@app.post("/api/visit")
def record_visit():
    if not _allow_public_write(real_ip()):
        return jsonify({"ok": False, "error": "rate_limited"}), 429

    data = request.get_json(
        silent=True
    ) or {}

    visit_id = clean(
        data.get("visit_id"),
        80
    )

    if not visit_id:
        return jsonify({
            "ok": False
        }), 400

    now = datetime.now(
        timezone.utc
    ).isoformat()

    ip = real_ip()

    country = clean(
        data.get("country")
        or
        request.headers.get(
            "CF-IPCountry"
        ),
        32
    )

    colo = clean(
        data.get("colo"),
        32
    )

    http_proto = clean(
        data.get("http"),
        32
    )

    tls = clean(
        data.get("tls"),
        64
    )

    warp = clean(
        data.get("warp"),
        16
    )

    path = clean(
        data.get("path"),
        400
    )

    referrer = clean(
        data.get("referrer"),
        1000
    )

    ua = clean(
        request.headers.get(
            "User-Agent"
        ),
        1500
    )

    language = clean(
        data.get("language"),
        64
    )

    timezone_name = clean(
        data.get("timezone"),
        128
    )

    screen = clean(
        data.get("screen"),
        64
    )

    viewport = clean(
        data.get("viewport"),
        64
    )

    platform = clean(
        data.get("platform"),
        128
    )

    conn = db()

    cleanup_old_rows(conn)

    cur = conn.execute("""
    INSERT OR IGNORE INTO visits (
        visit_id,
        ts,
        ip,
        country,
        colo,
        http_proto,
        tls,
        warp,
        path,
        referrer,
        ua,
        language,
        timezone,
        screen,
        viewport,
        platform
    )
    VALUES (
        ?,?,?,?,?,?,?,?,
        ?,?,?,?,?,?,?,?
    )
    """, (        visit_id,
        now,
        ip,
        country,
        colo,
        http_proto,
        tls,
        warp,
        path,
        referrer,
        ua,
        language,
        timezone_name,
        screen,
        viewport,
        platform
    ))

    if cur.rowcount and visit_log.is_visitor_path(path):
        visit_log.bump(conn, now)
    conn.commit()
    conn.close()

    owned = list(session.get("owned_visit_ids") or [])
    if visit_id and visit_id not in owned:
        owned.append(visit_id)
        session["owned_visit_ids"] = owned[-20:]

    return jsonify({
        "ok": True,
        "visit_token": _visit_token(visit_id),
    })


@app.post("/api/visitor-location")
def save_location():
    caller_ip = real_ip()
    if not _allow_public_write(caller_ip):
        return jsonify({"ok": False, "error": "rate_limited"}), 429

    data = request.get_json(
        silent=True
    ) or {}

    visit_id = clean(
        data.get("visit_id"),
        80
    )
    if not visit_id:
        return jsonify({"ok": False, "error": "invalid visit_id"}), 400

    owned = list(session.get("owned_visit_ids") or [])
    tok = str(data.get("visit_token") or "").strip()
    tok_ok = bool(tok) and hmac.compare_digest(tok, _visit_token(visit_id))
    if visit_id not in owned and not tok_ok:
        return jsonify({"ok": False, "error": "forbidden"}), 403

    try:
        lat = float(
            data["lat"]
        )

        lon = float(
            data["lon"]
        )

        accuracy = float(
            data.get(
                "accuracy",
                0
            )
        )

    except (ValueError, TypeError, KeyError):
        return jsonify({
            "ok": False,
            "error": "invalid coordinates"
        }), 400


    if not (
        -90 <= lat <= 90
        and
        -180 <= lon <= 180
    ):
        return jsonify({
            "ok": False,
            "error": "invalid range"
        }), 400


    address = clean(
        data.get("address"),
        1200
    )


    conn = db()

    cur = conn.execute("""
    UPDATE visits
    SET
        lat=?,
        lon=?,
        accuracy=?,
        address=?,
        location_shared=1
    WHERE visit_id=? AND ip=?
    """, (
        lat,
        lon,
        accuracy,
        address,
        visit_id,
        caller_ip
    ))

    conn.commit()
    conn.close()


    if cur.rowcount == 0:
        return jsonify({
            "ok": False,
            "error": "visit not found"
        }), 404


    return jsonify({
        "ok": True
    })


def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):

        if not session.get(
            "ceylan_admin"
        ):
            # API 请求必须返回 JSON，不能重定向。
            # 之前这里一律 redirect 到登录页，前端 fetch 拿到 HTML 后
            # JSON.parse 就报 "Unexpected token '<'"——会话一过期面板满屏报错。
            if request.path.startswith("/admin/api/"):
                return jsonify({"error": "unauthorized", "need_login": True}), 401
            return redirect(
                url_for(
                    "admin_login"
                )
            )

        return fn(
            *args,
            **kwargs
        )

    return wrapped


def _current_role():
    """当前会话角色。旧会话只有 ceylan_admin 没有 role，一律按 admin 对待，
    部署时在线的管理员不会被降级。"""
    if not session.get("ceylan_admin"):
        return None
    return session.get("ceylan_role") or "admin"


_OBSERVER_SENSITIVE_READS = {
    "/admin/api/bot/napcat/qr",
    "/admin/api/bot/photo",
    "/admin/api/bot/photo/file",
    "/admin/api/bot/wishes",
    "/admin/api/bot/custom-memory",
    "/admin/clipboard",
    "/admin/api/clipboard",
}


def _same_origin_host(url_str, host):
    parsed = urlsplit(str(url_str or "").strip())
    netloc = parsed.netloc.lower()
    if not netloc:
        return True
    if netloc == host:
        return True
    if ":" not in host:
        req_host = (urlsplit("http://" + host).hostname or "").lower()
        return bool(req_host and (parsed.hostname or "").lower() == req_host)
    return False


@app.before_request
def _admin_csrf_origin_gate():
    # 对所有管理端写请求统一做跨站 Origin / Sec-Fetch-Site 校检，覆盖各扩展子模块。
    if not request.path.startswith("/admin") or request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    if request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site":
        return jsonify({"error": "csrf_origin"}), 403
    host = (request.host or "").strip().lower()
    origin = (request.headers.get("Origin") or "").strip()
    if origin:
        if not _same_origin_host(origin, host):
            return jsonify({"error": "csrf_origin"}), 403
    else:
        ref = (request.headers.get("Referer") or "").strip()
        if ref and not _same_origin_host(ref, host):
            return jsonify({"error": "csrf_origin"}), 403
    return None


@app.before_request
def _observer_readonly_gate():
    # 观察员能看整个面板，但任何写操作与私人敏感数据读取都不放行。
    if _current_role() != "observer":
        return None
    if request.method in ("GET", "HEAD", "OPTIONS"):
        if request.path in _OBSERVER_SENSITIVE_READS or request.path.startswith("/admin/api/clipboard/"):
            if request.path.startswith("/admin/api/"):
                return jsonify({"error": "observer_readonly",
                                "message": "观察员账号无权读取私人数据或登录凭据"}), 403
            return Response("观察员账号无权访问该私人页面", status=403, mimetype="text/plain")
        return None
    if request.path == "/admin/login":
        return None  # 允许换账号登录（仍要凭据）
    if request.path.startswith("/admin"):
        if request.path.startswith("/admin/api/"):
            return jsonify({"error": "observer_readonly",
                            "message": "观察员账号只读，不能修改面板"}), 403
        return Response("观察员账号只读，不能修改面板", status=403,
                        mimetype="text/plain")
    return None


@app.get("/admin/api/me")
def admin_me():
    role = _current_role()
    if role is None:
        return jsonify({"error": "unauthorized", "need_login": True}), 401
    return jsonify({"ok": True, "role": role,
                    "username": OBSERVER_USER if role == "observer" else ADMIN_USER})


LOGIN_TEMPLATE = (WEB_ROOT / "admin-login.html").read_text(encoding="utf-8")

def _safe_admin_next():
    nxt = (request.args.get("next") or request.form.get("next") or "").strip()
    if nxt.startswith("/admin") and not nxt.startswith("//"):
        return nxt
    return "/admin/dashboard"


@app.route("/chat")
def direct_chat_shortcut():
    if session.get("ceylan_admin"):
        return redirect("/admin/chat")
    return redirect(url_for("admin_login", next="/admin/chat"))


@app.route(
    "/admin/login",
    methods=[
        "GET",
        "POST"
    ]
)
def admin_login():

    if session.get(
        "ceylan_admin"
    ):
        return redirect(_safe_admin_next())


    error = ""

    ip = real_ip()

    now = time.time()

    record = LOGIN_FAILURES.get(
        ip,
        {
            "count": 0,
            "until": 0
        }
    )


    if record["until"] > now:

        remaining = int(
            record["until"]
            -
            now
        )

        error = (
            f"登录失败次数过多，"
            f"请 {remaining} 秒后重试。"
        )

        return render_template_string(
            LOGIN_TEMPLATE,
            error=error, site_name=SITE_DISPLAY_NAME, bot_name=BOT_DISPLAY_NAME,
            asset_version=asset_version()
        ), 429


    if request.method == "POST":

        username = request.form.get(
            "username",
            ""
        )

        password = request.form.get(
            "password",
            ""
        )


        if (
            username == ADMIN_USER
            and
            check_password_hash(
                ADMIN_HASH,
                password
            )
        ):

            LOGIN_FAILURES.pop(
                ip,
                None
            )

            session.clear()

            session[
                "ceylan_admin"
            ] = True

            session["ceylan_role"] = "admin"

            session.permanent = True

            return redirect(_safe_admin_next())

        if (
            OBSERVER_USER
            and OBSERVER_HASH
            and username == OBSERVER_USER
            and check_password_hash(
                OBSERVER_HASH,
                password
            )
        ):

            LOGIN_FAILURES.pop(
                ip,
                None
            )

            session.clear()

            # 读接口全都查 ceylan_admin；写操作由 _observer_readonly_gate 拦。
            session["ceylan_admin"] = True
            session["ceylan_role"] = "observer"

            session.permanent = True

            return redirect(_safe_admin_next())


        record["count"] += 1

        if record["count"] >= 5:

            record["until"] = (
                now + 600
            )

            record["count"] = 0


        LOGIN_FAILURES[
            ip
        ] = record
        if len(LOGIN_FAILURES) > 2048:
            for k in [k for k, v in list(LOGIN_FAILURES.items()) if v.get("until", 0) <= now]:
                if k != ip:
                    LOGIN_FAILURES.pop(k, None)
            while len(LOGIN_FAILURES) > 2048:
                oldest = next((k for k in LOGIN_FAILURES if k != ip), None)
                if oldest is None:
                    break
                LOGIN_FAILURES.pop(oldest, None)

        time.sleep(0.7)

        error = "用户名或密码错误。"


    return render_template_string(
        LOGIN_TEMPLATE,
        error=error, site_name=SITE_DISPLAY_NAME, bot_name=BOT_DISPLAY_NAME,
        asset_version=asset_version()
    )


@app.route("/admin/logout")
def admin_logout():

    session.clear()

    return redirect(
        url_for(
            "admin_login"
        )
    )



@app.route("/admin", strict_slashes=False)
@admin_required
def admin_root():
    if DASHBOARD_TEMPLATE_PATH.is_file():
        return dashboard_page()
    return render_console('overview', OVERVIEW_TEMPLATE, bot=get_bot_status(), detailed=False, **console_data())


@app.route("/admin/legacy")
@admin_required
def admin_legacy():
    '''旧版控制台，保留作备用。'''
    return render_console('overview', OVERVIEW_TEMPLATE, bot=get_bot_status(), detailed=False, **console_data())




@app.route("/admin/api/visits")
@admin_required
def api_visits():
    """访客统计的 JSON 版，供新控制台前端使用。"""
    try:
        data = console_data(limit=40)
        trend = data.get("trend") or {}
        rows = []
        for r in (data.get("rows") or []):
            rows.append({
                "time": r.get("time_cn") or r.get("ts") or "",
                "ip": r.get("ip") or "",
                "path": r.get("path") or "",
                "ua": r.get("client_type") or "",
                "bot": r.get("bot_name") or "",
                "location": r.get("location") or "",
            })
        plot = trend.get("plot") or []
        st = data.get("stats") or {}
        # 「访客统计到底在数什么」以前只能猜，而且猜错了：面板写「后台不记」，
        # 实际现网 1000 条里 628 条是 /admin*。现在口径和代码是同一份（visit_log）。
        since = st.get("lifetime_since") or ""
        return jsonify({"ok": True, "stats": dict(st),
                        "trend": {"values": [p.get("value") for p in plot],
                                  "labels": [p.get("label") for p in plot],
                                  "dates": [p.get("date") for p in plot],
                                  "peak": trend.get("peak", 0),
                                  "total": trend.get("total", 0)},
                        "meta": {"window_days": 7,
                                 "retention_days": RETENTION_DAYS,
                                 "dedupe_seconds": 60,
                                 "counts": ("一条 = 一次公开页面的 GET 请求；"
                                            "后台自己、接口、静态资源都不算访客；"
                                            "同一 IP + 同一页面 60 秒内只记一条；"
                                            "里面包含爬虫和互联网扫描器"),
                                 "lifetime": ("累计 %s 次，从 %s 开始记"
                                              % (st.get("lifetime", 0), since)
                                              if since else "还没有记录"),
                                 "stored": "明细留最近 %d 天：公开页面 %s 条；"
                                           "另有 %s 条是后台自己、接口与静态资源，"
                                           "不计入访客，累计也不含它们"
                                           % (RETENTION_DAYS, st.get("total", 0),
                                              st.get("ignored", 0)),
                                 "unique_ips": "近 %d 天内出现过的不同 IP 数，不是「人数」"
                                               % RETENTION_DAYS,
                                 "today": "滚动 24 小时，不是自然日",
                                 "locations": "访客在网站上主动共享过位置的记录数"},
                        "rows": rows})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:150]})

@app.route("/admin/visitors")
@admin_required
def admin_visitors():
    return render_console('visitors', VISITORS_TEMPLATE, detailed=True, **console_data(300))


@app.route("/admin/export.csv")
@admin_required
def admin_export():

    conn = db()

    rows = conn.execute("""
    SELECT *
    FROM visits
    WHERE ts >= ?
    ORDER BY id DESC
    """, ((datetime.now(timezone.utc)-timedelta(days=RETENTION_DAYS)).isoformat(),)).fetchall()

    conn.close()


    output = io.StringIO()

    writer = csv.writer(
        output
    )


    writer.writerow([
        "time_utc",
        "ip",
        "country",
        "cloudflare_edge",
        "path",
        "referrer",
        "platform",
        "language",
        "timezone",
        "screen",
        "viewport",
        "latitude",
        "longitude",
        "accuracy_m",
        "address",
        "location_shared",
        "user_agent"
    ])


    for r in rows:

        writer.writerow([
            _csv_safe(r["ts"]),
            _csv_safe(r["ip"]),
            _csv_safe(r["country"]),
            _csv_safe(r["colo"]),
            _csv_safe(r["path"]),
            _csv_safe(r["referrer"]),
            _csv_safe(r["platform"]),
            _csv_safe(r["language"]),
            _csv_safe(r["timezone"]),
            _csv_safe(r["screen"]),
            _csv_safe(r["viewport"]),
            r["lat"],
            r["lon"],
            r["accuracy"],
            _csv_safe(r["address"]),
            r["location_shared"],
            _csv_safe(r["ua"]),
        ])


    return Response(
        "\ufeff"
        +
        output.getvalue(),
        mimetype=(
            "text/csv;"
            "charset=utf-8"
        ),
        headers={
            "Content-Disposition":
            "attachment;"
            "filename=ceylan-visitors.csv"
        }
    )


import json
import hmac
import math
import tempfile

BOT_STATUS_FILE = os.environ.get('CEYLAN_BOT_STATUS_FILE', './data/bot_status.json')
BOT_STALE_SECONDS = 180

def get_bot_status():
    keys = ('qq', 'model', 'memory', 'patrol', 'last_message', 'last_patrol', 'tokens', 'groups', 'memory_count', 'cpu', 'memory_percent', 'uptime', 'received_at', 'online')
    result = dict.fromkeys(keys)
    raw = {}
    try:
        with open(BOT_STATUS_FILE, encoding='utf-8') as f:
            value = json.load(f)
            if isinstance(value, dict):
                raw = value
    except (OSError, ValueError):
        pass
    result.update({k: raw.get(k) for k in keys})
    result['fresh'] = False
    result['updated_label'] = '尚未收到心跳'
    try:
        received = datetime.fromisoformat(raw['received_at'])
        age = (datetime.now(timezone.utc) - received).total_seconds()
        result['fresh'] = 0 <= age <= BOT_STALE_SECONDS
        result['updated_label'] = received.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%m-%d %H:%M:%S')
    except (KeyError, ValueError, TypeError):
        pass
    result['label'] = '正常接收' if result['fresh'] else ('心跳超时' if result['received_at'] else '等待接入')
    result['tone'] = 'ok' if result['fresh'] else 'warn'
    states = {'online': '运行中', 'offline': '未运行', 'unknown': '未上报', 'error': '异常'}
    result['components'] = {k: states.get(raw.get(k), '未上报') if isinstance(raw.get(k), str) else '未上报' for k in ('napcat', 'bridge', 'openclaw')}
    result['qq_label'] = ('在线' if raw.get('online') is True else '离线' if raw.get('online') is False else '未上报') if result['fresh'] else '待确认'
    return result

@app.post('/api/bot/status')
def receive_bot_status():
    token = os.environ.get('CEYLAN_BOT_TOKEN', '')
    if len(token) < 32:
        return jsonify(ok=False, error='heartbeat receiver not configured'), 503
    supplied = request.headers.get('Authorization', '')
    if not hmac.compare_digest(supplied.encode(), ('Bearer ' + token).encode()):
        return jsonify(ok=False, error='unauthorized'), 401
    if request.content_length is not None and request.content_length > 16384:
        return jsonify(ok=False, error='payload too large'), 413
    # Limit reads even for chunked requests without a Content-Length header.
    payload = request.stream.read(16385)
    if len(payload) > 16384:
        return jsonify(ok=False, error='payload too large'), 413
    if not request.is_json:
        return jsonify(ok=False, error='JSON required'), 415
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return jsonify(ok=False, error='invalid JSON'), 400
    if not isinstance(data, dict):
        return jsonify(ok=False, error='object required'), 400
    data.pop('last_update', None)
    for key in ('napcat', 'bridge', 'openclaw'):
        if data.get(key) == 'running':
            data[key] = 'online'
    allowed = {'online', 'qq', 'model', 'napcat', 'bridge', 'openclaw', 'memory', 'patrol', 'last_message', 'last_patrol', 'groups', 'memory_count', 'tokens', 'cpu', 'memory_percent', 'uptime'}
    if set(data) - allowed:
        return jsonify(ok=False, error='unknown fields'), 400
    for key, value in data.items():
        if value is None:
            continue
        if key == 'online':
            valid = type(value) is bool
        elif key in ('napcat', 'bridge', 'openclaw'):
            valid = isinstance(value, str) and value in ('online', 'offline', 'unknown', 'error')
        elif key in ('groups', 'memory_count', 'tokens', 'uptime'):
            valid = type(value) is int and 0 <= value <= 10**15
        elif key in ('cpu', 'memory_percent'):
            valid = type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100
        else:
            valid = isinstance(value, str) and len(value) <= 300
        if not valid:
            return jsonify(ok=False, error='invalid field: ' + key), 400
    data['received_at'] = datetime.now(timezone.utc).isoformat()
    temp_path = None
    try:
        # One atomic snapshot, safe for concurrent Gunicorn readers.
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=os.path.dirname(BOT_STATUS_FILE), prefix='.bot-', delete=False) as f:
            temp_path = f.name
            json.dump(data, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, BOT_STATUS_FILE)
    except OSError:
        app.logger.exception('Could not save bot heartbeat')
        return jsonify(ok=False, error='status storage unavailable'), 503
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
    return jsonify(ok=True, received_at=data['received_at'])

_COMPRESSIBLE_MIMES = frozenset({
    'text/html',
    'application/json',
    'text/css',
    'application/javascript',
    'text/javascript',
    'image/svg+xml',
})


@app.after_request
def protect_admin_response(response):
    # 静态资源（/admin/assets/ 与 /admin/sanctum/）例外：它们应当被浏览器长期缓存。
    # 强行 no-store 会让首屏每次都重新拉取 JS/CSS/背景图。
    if request.path.startswith('/admin/assets/') or request.path.startswith('/admin/sanctum/'):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        return response
    if request.path.startswith('/admin') or request.path == '/api/bot/status':
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
    if (
        response.status_code == 200
        and not response.direct_passthrough
        and 'Content-Encoding' not in response.headers
        and response.mimetype in _COMPRESSIBLE_MIMES
        and 'gzip' in request.headers.get('Accept-Encoding', '').lower()
    ):
        body = response.get_data()
        if len(body) >= 1024:
            compressed = gzip.compress(body, compresslevel=6)
            if len(compressed) < len(body):
                response.set_data(compressed)
                response.headers['Content-Encoding'] = 'gzip'
                response.headers['Content-Length'] = str(len(compressed))
                vary = response.headers.get('Vary', '')
                if 'accept-encoding' not in vary.lower():
                    response.headers.add('Vary', 'Accept-Encoding')
    return response

def console_data(limit=6):
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=RETENTION_DAYS)).isoformat()
    conn = db()
    try:
        # 明细里还留着历史上把后台自己算成访客的那几百条：读的时候按同一个口径剔掉，
        # 不删数据（原始访问日志仍然可查），但面板上的每个数字都只数公开页面。
        stats = dict(conn.execute('''SELECT COUNT(*) AS total, COUNT(DISTINCT ip) AS unique_ips,
            COALESCE(SUM(location_shared=1),0) AS locations,
            COALESCE(SUM(ts>=?),0) AS today FROM visits WHERE ts>=? AND %s''' % visit_log.PUBLIC_SQL,
            ((now-timedelta(hours=24)).isoformat(), cutoff) + visit_log.PUBLIC_PARAMS).fetchone())
        # 「累计」不能数 visits 的行数：那张表按保留期删行，数字涨到窗口满就再也不动。
        # 计数器在 visit_days 里，只加不删，所以它才是累计。
        life_total, life_first, life_last = visit_log.lifetime(conn)
        stats["lifetime"] = life_total
        stats["lifetime_since"] = life_first
        stats["lifetime_until"] = life_last
        # 明细表里还留着历史上把后台自己算成访客的那些行。不删（原始访问日志仍然可查），
        # 但也不能让「明细 1003 条」和「累计 348 次」并排出现却不解释差在哪。
        stats["ignored"] = conn.execute(
            'SELECT COUNT(*) FROM visits WHERE ts>=? AND NOT %s' % visit_log.PUBLIC_SQL,
            (cutoff,) + visit_log.PUBLIC_PARAMS).fetchone()[0]
        raw = conn.execute('SELECT * FROM visits WHERE ts>=? AND %s ORDER BY id DESC LIMIT ?'
                           % visit_log.PUBLIC_SQL,
                           (cutoff,) + visit_log.PUBLIC_PARAMS + (limit,)).fetchall()
        zone = ZoneInfo('Asia/Shanghai')
        today = now.astimezone(zone).date()
        first = today - timedelta(days=6)
        days = [(first + timedelta(days=i)).isoformat() for i in range(7)]
        values = visit_log.series(conn, days)
    finally:
        conn.close()
    rows = []
    for raw_row in raw:
        row = dict(raw_row)
        try:
            row['time_cn'] = datetime.fromisoformat(row['ts']).astimezone(zone).strftime('%m-%d %H:%M:%S')
        except (ValueError, TypeError):
            row['time_cn'] = row['ts']
        row.update(parse_client_ua(row.get('ua')))
        rows.append(row)
    plot = []
    peak = max(values, default=0)
    for i, value in enumerate(values):
        date = first + timedelta(days=i)
        plot.append(dict(x=40+i*96, y=round(141-123*value/max(1,peak),2), value=value, label=date.strftime('%m/%d'), date=date.isoformat()))
    points = ' '.join(f"{p['x']},{p['y']}" for p in plot)
    area = 'M40,141 L' + ' L'.join(f"{p['x']},{p['y']}" for p in plot) + ' L616,141 Z'
    return dict(stats=stats, rows=rows, trend=dict(plot=plot,points=points,area=area,peak=peak,total=sum(values)))

def render_console(active, body, **context):
    metadata = {
        'overview': ('控制台总览', 'OVERVIEW', '网站访问、服务器资源与机器人状态，一览可见。'),
        'visitors': ('访客分析', 'AUDIENCE', '了解访问来源、客户端与访客主动共享的位置。'),
        'bot': (BOT_DISPLAY_NAME, SITE_TAGLINE, '查看机器人节点心跳、服务状态与业务指标。'),
    }
    title, eyebrow, subtitle = metadata[active]
    return render_template_string(CONSOLE_BASE.replace('__BODY__', body).replace('__SCRIPT__', CONSOLE_SCRIPT),
        title=title, eyebrow=eyebrow, subtitle=subtitle, active=active,
        now_label=datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%m-%d %H:%M'),
        icons=CONSOLE_ICONS, retention=RETENTION_DAYS, site_name=SITE_DISPLAY_NAME,
        bot_name=BOT_DISPLAY_NAME, bot_node_label=BOT_NODE_LABEL,
        asset_version=asset_version(), **context)

@app.route('/admin/bot')
@admin_required
def admin_bot():
    return render_console('bot', BOT_TEMPLATE, bot=get_bot_status())


CONSOLE_BASE = r'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{{ title }} · CeylanCLC</title><link rel="stylesheet" href="{{ url_for('admin_asset', name='console-legacy.css', v=asset_version) }}"><style></style></head><body><aside class="sidebar"><a class="brand" href="/admin">CEYLAN<span>CLC</span></a><div class="brand-sub">ENGINEERING CONSOLE</div><div class="nav-label">WORKSPACE</div><nav>{% for key,label,href in [('overview','返回控制台','/admin'),('visitors','访客分析','/admin/visitors'),('bot','弹性机器人','/admin/bot')] %}<a class="nav-item {{ 'active' if active==key else '' }}" href="{{href}}" {% if active==key %}aria-current="page"{% endif %}>{{ icons[{'overview':'grid','visitors':'visitors','bot':'bot'}[key]]|safe }}{{label}}</a>{% endfor %}</nav><div class="nav-bottom"><div class="side-node"><span class="dot"></span> CeylanCLC 主节点<div class="sub" style="margin-top:5px">Debian · 网站服务</div></div><a class="nav-item" href="/">{{icons.home|safe}}返回网站</a><a class="nav-item" href="/admin/logout">{{icons.logout|safe}}退出登录</a></div></aside><main class="main"><header class="topbar"><span>工作空间 <span style="padding:0 10px;color:var(--muted)">/</span> {{title}}</span><div class="top-right"><time>{{now_label}} CST</time><a href="/admin/logout" title="退出登录">退出</a><span class="avatar" title="管理员">C</span></div></header>__BODY__<footer class="footer"><span>CEYLANCLC / ENGINEERING LAB</span><span>数据截至 {{now_label}} · 中国标准时间</span></footer></main>__SCRIPT__</body></html>'''

CONSOLE_ICONS = {'grid': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>', 'visitors': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 20v-2a5 5 0 0 1 10 0v2M16 13a5 5 0 0 1 5 5v2"/><circle cx="8" cy="7" r="4"/><path d="M16 3a4 4 0 0 1 0 8"/></svg>', 'bot': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="7" width="16" height="14" rx="4"/><path d="M12 3v4M8 13v2M16 13v2M9 18h6M1 11v6M23 11v6"/></svg>', 'arrow': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14m-5-5 5 5-5 5"/></svg>', 'export': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/></svg>', 'home': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 10 9-7 9 7v11H3ZM9 21v-8h6v8"/></svg>', 'logout': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 3H3v18h6M9 12h12m-5-5 5 5-5 5"/></svg>', 'pulse': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12h5l3-8 4 16 3-8h5"/></svg>', 'globe': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></svg>', 'clock': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/></svg>'}

CONSOLE_SCRIPT = r'''<script>
const search=document.getElementById('visit-search');if(search){search.addEventListener('input',()=>{const q=search.value.trim().toLocaleLowerCase();let n=0;document.querySelectorAll('[data-visit]').forEach(r=>{r.hidden=!r.dataset.search.toLocaleLowerCase().includes(q);if(!r.hidden)n++});document.getElementById('row-count').textContent=n+' 条匹配记录';document.getElementById('no-results').hidden=n!==0;});}
async function loadResources(){if(!document.getElementById('resource-status'))return;try{const response=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(8000)});if(!response.ok)throw Error('status');const s=await response.json();for(const k of ['cpu','memory','disk']){if(!Number.isFinite(s[k]))throw Error('data');document.getElementById(k+'-value').textContent=s[k]+'%';document.getElementById(k+'-bar').style.width=Math.max(0,Math.min(100,s[k]))+'%';}document.getElementById('uptime').textContent=Math.floor(s.uptime/86400)+'天 '+Math.floor(s.uptime%86400/3600)+'小时';document.getElementById('load').textContent=s.load;const tag=document.getElementById('resource-status');tag.textContent='实时 · 15s';tag.className='pill ok';}catch(e){const tag=document.getElementById('resource-status');tag.textContent='读取失败';tag.className='pill warn';for(const k of ['cpu','memory','disk']){document.getElementById(k+'-value').textContent='—';document.getElementById(k+'-bar').style.width='0';}document.getElementById('uptime').textContent='—';document.getElementById('load').textContent='—';}}
loadResources();setInterval(()=>{if(!document.hidden)loadResources()},15000);
</script>'''

OVERVIEW_TEMPLATE = r'''<section class="page-heading"><div><p class="eyebrow">{{eyebrow}}</p><h1>{{title}}</h1><p class="sub">{{subtitle}}</p></div><div class="actions"><a class="button" href="{{request.path}}">刷新数据</a><a class="button primary" href="/admin/export.csv">{{icons.export|safe}}导出 CSV</a></div></section><section class="stats">{% for label,value,note,ic in [('近 24 小时访问',stats.today,'滚动 24 小时 · 含爬虫请求','pulse'),('30 天访问记录',stats.total,'按访问记录计数','visitors'),('独立公网 IP',stats.unique_ips,'近 30 天 · 按公网 IP 去重','globe'),('主动共享位置',stats.locations,'访客主动授权的记录','clock')] %}<article class="stat"><div class="stat-top">{{label}}{{icons[ic]|safe}}</div><strong>{{value}}</strong><small>{{note}}</small></article>{% endfor %}</section><div class="grid"><section class="panel"><div class="panel-head"><div><h2>访问趋势</h2><p class="sub">最近 7 天 · 每日访问记录</p></div><span class="pill">中国标准时间</span></div><div class="panel-body">{% if trend.total %}<svg class="chart" viewBox="0 0 650 176" preserveAspectRatio="none" role="img" aria-label="最近七天访问量趋势"><defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#5bd5ef" stop-opacity=".17"/><stop offset="1" stop-color="#5bd5ef" stop-opacity="0"/></linearGradient></defs>{% for y in [18,59,100,141] %}<line x1="35" x2="634" y1="{{y}}" y2="{{y}}" stroke="#233143" stroke-dasharray="3 5"/>{% endfor %}<text x="0" y="22">{{trend.peak}}</text><text x="8" y="145">0</text><path d="{{trend.area}}" fill="url(#area)"/><polyline points="{{trend.points}}" fill="none" stroke="#6adbf0" stroke-width="2.5" vector-effect="non-scaling-stroke"/>{% for p in trend.plot %}<circle cx="{{p.x}}" cy="{{p.y}}" r="3.5" fill="#0f1824" stroke="#6adbf0" stroke-width="2"><title>{{p.date}}：{{p.value}} 次访问</title></circle><text x="{{p.x}}" y="170" text-anchor="middle">{{p.label}}</text>{% endfor %}</svg>{% else %}<div class="empty"><b>近 7 天暂无访问数据</b>收到访问记录后将自动生成趋势。</div>{% endif %}<div class="chart-note"><span>合计 {{trend.total}} 次访问</span><span>每日峰值 {{trend.peak}}</span></div></div></section><section class="panel"><div class="panel-head"><h2>服务器资源</h2><span id="resource-status" class="pill">读取中</span></div><div class="panel-body">{% for key,label in [('cpu','CPU 使用率'),('memory','内存使用率'),('disk','磁盘使用率')] %}<div class="resource"><div class="resource-line"><span>{{label}}</span><b id="{{key}}-value">—</b></div><div class="track"><i id="{{key}}-bar" style="width:0"></i></div></div>{% endfor %}<div class="resource-foot"><span>运行 <b id="uptime">—</b></span><span>负载 <b id="load">—</b></span></div></div></section><section class="panel"><div class="panel-head"><div><h2>最近访客</h2><p class="sub">最新 6 条访问记录</p></div><a href="/admin/visitors">全部记录 ↗</a></div><div class="table-scroll"><table><thead><tr><th>访问时间</th><th>公网 IP / 地区</th><th>客户端</th><th>访问页面</th><th>访问类型</th>{% if detailed %}<th>详情</th>{% endif %}</tr></thead><tbody>{% for r in rows %}<tr data-visit data-search="{{(r.ip or '') ~ ' ' ~ (r.country or '') ~ ' ' ~ r.browser_name ~ ' ' ~ r.os_name ~ ' ' ~ (r.path or '') ~ ' ' ~ r.client_type}}"><td>{{r.time_cn}}<small>中国标准时间</small></td><td><span class="mono">{{r.ip or '—'}}</span><small>{{r.country or '未知地区'}}{% if r.colo %} · {{r.colo}}{% endif %}</small></td><td>{{r.browser_name}}<small>{{r.os_name}}</small></td><td><span class="mono">{{(r.path or '/')[:42]}}</span></td><td><span class="pill {{'warn' if r.bot_level in ['bot','suspected'] else ''}}">{{r.client_type}}</span></td>{% if detailed %}<td><details><summary>查看详情</summary><div class="details">{% for key,label in [('path','完整路径'),('referrer','来源'),('ua','User-Agent'),('language','语言'),('timezone','时区'),('screen','屏幕'),('viewport','视口'),('platform','平台'),('colo','Cloudflare 节点'),('http_proto','HTTP 协议'),('tls','TLS'),('warp','WARP'),('bot_name','爬虫名称')] %}<div class="kv"><span>{{label}}</span><b>{{r[key] or '—'}}</b></div>{% endfor %}<div class="kv"><span>位置共享</span><b>{{'已主动授权' if r.location_shared else '未共享'}}</b></div>{% if r.location_shared %}<div class="kv"><span>纬度 / 经度 / 精度</span><b>{{r.lat}} / {{r.lon}} / {{r.accuracy}} m</b></div><div class="kv"><span>地址</span><b>{{r.address or '—'}}</b></div>{% endif %}</div></details></td>{% endif %}</tr>{% else %}<tr><td colspan="{{6 if detailed else 5}}" class="empty"><b>暂时没有访问记录</b>网站收到新的访问上报后，记录会显示在这里。</td></tr>{% endfor %}</tbody></table></div><div class="table-footer"><span>含自动化与爬虫访问</span><span>记录保留 {{retention}} 天</span></div></section><section class="panel"><div class="panel-head"><h2>弹性机器人</h2><a href="/admin/bot">查看详情 ↗</a></div><div class="panel-body"><div class="bot-summary"><div class="bot-avatar">{{icons.bot|safe}}</div><div><h3>弹性 / QQ AI</h3><div class="sub">腾讯云 · 机器人节点</div></div><span class="pill {{bot.tone}}" style="margin-left:auto">{{bot.label}}</span></div><div class="kv"><span>当前模型</span><b>{{bot.model or '未上报'}}</b></div><div class="kv"><span>QQ 账号</span><b>{{bot.qq or '未上报'}}</b></div><div class="kv"><span>最后心跳</span><b>{{bot.updated_label}}</b></div><div class="service-grid">{% for key,label in [('napcat','NapCat'),('bridge','QQ Bridge'),('openclaw','OpenClaw')] %}<div class="service"><span>{{label}}</span>{{bot.components[key]}}</div>{% endfor %}</div></div></section></div>'''

VISITORS_TEMPLATE = r'''<section class="page-heading"><div><p class="eyebrow">{{eyebrow}}</p><h1>{{title}}</h1><p class="sub">{{subtitle}}</p></div><div class="actions"><a class="button" href="{{request.path}}">刷新数据</a><a class="button primary" href="/admin/export.csv">{{icons.export|safe}}导出 CSV</a></div></section><section class="stats">{% for label,value,note,ic in [('近 24 小时访问',stats.today,'滚动 24 小时 · 含爬虫请求','pulse'),('30 天访问记录',stats.total,'按访问记录计数','visitors'),('独立公网 IP',stats.unique_ips,'近 30 天 · 按公网 IP 去重','globe'),('主动共享位置',stats.locations,'访客主动授权的记录','clock')] %}<article class="stat"><div class="stat-top">{{label}}{{icons[ic]|safe}}</div><strong>{{value}}</strong><small>{{note}}</small></article>{% endfor %}</section><section class="panel"><div class="panel-head" style="flex-wrap:wrap"><div><h2>访问明细</h2><p class="sub">最近 300 条 · 客户端类型基于 UA 推断</p></div><div class="toolbar"><input id="visit-search" class="search" type="search" placeholder="搜索 IP、地区、设备或路径" aria-label="搜索当前访客记录"></div></div><div class="table-scroll"><table><thead><tr><th>访问时间</th><th>公网 IP / 地区</th><th>客户端</th><th>访问页面</th><th>访问类型</th>{% if detailed %}<th>详情</th>{% endif %}</tr></thead><tbody>{% for r in rows %}<tr data-visit data-search="{{(r.ip or '') ~ ' ' ~ (r.country or '') ~ ' ' ~ r.browser_name ~ ' ' ~ r.os_name ~ ' ' ~ (r.path or '') ~ ' ' ~ r.client_type}}"><td>{{r.time_cn}}<small>中国标准时间</small></td><td><span class="mono">{{r.ip or '—'}}</span><small>{{r.country or '未知地区'}}{% if r.colo %} · {{r.colo}}{% endif %}</small></td><td>{{r.browser_name}}<small>{{r.os_name}}</small></td><td><span class="mono">{{(r.path or '/')[:42]}}</span></td><td><span class="pill {{'warn' if r.bot_level in ['bot','suspected'] else ''}}">{{r.client_type}}</span></td>{% if detailed %}<td><details><summary>查看详情</summary><div class="details">{% for key,label in [('path','完整路径'),('referrer','来源'),('ua','User-Agent'),('language','语言'),('timezone','时区'),('screen','屏幕'),('viewport','视口'),('platform','平台'),('colo','Cloudflare 节点'),('http_proto','HTTP 协议'),('tls','TLS'),('warp','WARP'),('bot_name','爬虫名称')] %}<div class="kv"><span>{{label}}</span><b>{{r[key] or '—'}}</b></div>{% endfor %}<div class="kv"><span>位置共享</span><b>{{'已主动授权' if r.location_shared else '未共享'}}</b></div>{% if r.location_shared %}<div class="kv"><span>纬度 / 经度 / 精度</span><b>{{r.lat}} / {{r.lon}} / {{r.accuracy}} m</b></div><div class="kv"><span>地址</span><b>{{r.address or '—'}}</b></div>{% endif %}</div></details></td>{% endif %}</tr>{% else %}<tr><td colspan="{{6 if detailed else 5}}" class="empty"><b>暂时没有访问记录</b>网站收到新的访问上报后，记录会显示在这里。</td></tr>{% endfor %}</tbody></table></div><div id="no-results" class="empty" hidden>当前记录中没有匹配结果</div><div class="table-footer"><span id="row-count">{{rows|length}} 条记录</span><span>数据保留 {{retention}} 天 · 导出包含保留期内全部记录</span></div></section>'''

BOT_TEMPLATE = r'''<section class="page-heading"><div><p class="eyebrow">{{eyebrow}}</p><h1>{{title}}</h1><p class="sub">{{subtitle}}</p></div><div class="actions"><a class="button" href="{{request.path}}">刷新数据</a><a class="button primary" href="/admin/export.csv">{{icons.export|safe}}导出 CSV</a></div></section>{% if not bot.fresh %}<div class="notice">{{ '心跳已超时，下方内容为上次上报快照，不能代表当前在线状态。' if bot.received_at else '等待机器人节点首次上报。连接后，这里将显示最新服务状态。' }}</div>{% endif %}<section class="stats">{% for label,value,note,ic in [('心跳状态',bot.label,bot.updated_label,'pulse'),('QQ 连接',bot.qq_label,bot.qq or '账号未上报','bot'),('已加入群',bot.groups if bot.groups is not none else '—','由机器人业务状态上报','visitors'),('长期记忆数量',bot.memory_count if bot.memory_count is not none else '—','由机器人业务状态上报','grid')] %}<article class="stat"><div class="stat-top">{{label}}{{icons[ic]|safe}}</div><strong style="font-size:24px">{{value}}</strong><small>{{note}}</small></article>{% endfor %}</section><div class="grid"><section class="panel"><div class="panel-head"><h2>弹性机器人</h2><a href="/admin/bot">查看详情 ↗</a></div><div class="panel-body"><div class="bot-summary"><div class="bot-avatar">{{icons.bot|safe}}</div><div><h3>弹性 / QQ AI</h3><div class="sub">腾讯云 · 机器人节点</div></div><span class="pill {{bot.tone}}" style="margin-left:auto">{{bot.label}}</span></div><div class="kv"><span>当前模型</span><b>{{bot.model or '未上报'}}</b></div><div class="kv"><span>QQ 账号</span><b>{{bot.qq or '未上报'}}</b></div><div class="kv"><span>最后心跳</span><b>{{bot.updated_label}}</b></div><div class="service-grid">{% for key,label in [('napcat','NapCat'),('bridge','QQ Bridge'),('openclaw','OpenClaw')] %}<div class="service"><span>{{label}}</span>{{bot.components[key]}}</div>{% endfor %}</div></div></section><section class="panel"><div class="panel-head"><h2>机器人节点资源</h2><span class="pill">{{'最新快照' if bot.fresh else '非实时'}}</span></div><div class="panel-body">{% for key,label in [('cpu','CPU 使用率'),('memory_percent','内存使用率'),('uptime','节点运行时间'),('model','当前模型'),('memory','长期记忆状态'),('patrol','巡群状态'),('last_message','最近消息时间'),('last_patrol','最近巡群时间'),('tokens','累计 Token')] %}<div class="kv"><span>{{label}}</span><b>{{bot[key] if bot[key] is not none else '未上报'}}{{'%' if key in ['cpu','memory_percent'] and bot[key] is not none else ''}}{{' 秒' if key=='uptime' and bot[key] is not none else ''}}</b></div>{% endfor %}</div></section></div>'''



# Apply display branding at runtime. Internal CEYLAN_* variable names remain as
# compatibility aliases for existing deployments; they are not product names.
CONSOLE_BASE = (CONSOLE_BASE
    .replace('CEYLAN<span>CLC</span>', '{{site_name}}')
    .replace('CEYLANCLC / ENGINEERING LAB', '{{site_name}} / ENGINEERING LAB')
    .replace('CeylanCLC 主节点', '{{site_name}} 主节点')
    .replace('CeylanCLC', '{{site_name}}')
    .replace("('bot','弹性机器人','/admin/bot')", "('bot',bot_name,'/admin/bot')"))
OVERVIEW_TEMPLATE = (OVERVIEW_TEMPLATE
    .replace('弹性机器人', '{{bot_name}}')
    .replace('弹性 / QQ AI', '{{bot_name}} / QQ AI')
    .replace('腾讯云 · 机器人节点', '{{bot_node_label}}'))
BOT_TEMPLATE = (BOT_TEMPLATE
    .replace('弹性机器人', '{{bot_name}}')
    .replace('弹性 / QQ AI', '{{bot_name}} / QQ AI')
    .replace('腾讯云 · 机器人节点', '{{bot_node_label}}'))

# V2 extensions reuse the existing Flask instance and administrator session.
# 共享契约模块只有一份，在 bot/ 下；把 bot/ 追加到 sys.path 末尾，
# 使 website/ 自己的同名模块（project_config）仍优先解析。
import sys as _sys
_BOT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot")
if os.path.isdir(_BOT_DIR) and _BOT_DIR not in _sys.path:
    _sys.path.append(_BOT_DIR)

from ceylan_extensions import install as _install_ceylan_extensions
_install_ceylan_extensions(app, globals())

from ceylan_bot_console import install as _install_bot_console
_install_bot_console(app, globals())

from ceylan_bot_control import install as _install_bot_control
_install_bot_control(app, globals())

from ceylan_keys_web import install as _install_keys_v5
_install_keys_v5(app, globals())

from ceylan_fun_web import install as _install_fun_v6
_install_fun_v6(app, globals())

from ceylan_dashboard import install as _install_dashboard
_install_dashboard(app, globals())

from deployment import install as install_deployment

install_deployment(app)

# 首次运行「快速配置向导」：仅在未完成初始化时激活（data/.setup_complete 门控），
# 已配置的生产部署里完全惰性。见 website/setup_wizard.py。
from setup_wizard import install as _install_setup_wizard
_install_setup_wizard(app)
