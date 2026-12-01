"""Loopback-only bootstrap for the Windows and Linux release package."""

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
from threading import Lock, Thread
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

from bot.launcher_lock import acquire_lock, release_lock
from .startup import NoRedirect, data_path, endpoint, local_ready, read_env, wait_ready
from . import topology


PAGE = Path(__file__).with_suffix(".html")
TOPOLOGY_FORM = PAGE.with_name("topology_form.html")
LOOPBACK = "127.0.0.1"


def field(data, name, limit):
    raw = data.get(name, "")
    if not isinstance(raw, str) or len(raw) > limit or any(ord(c) < 32 for c in raw):
        raise ValueError("请检查输入长度与格式。")
    return raw.strip()


def model_config(data):
    base = field(data, "model_url", 255).rstrip("/")
    key = field(data, "model_key", 255)
    model = field(data, "model_name", 160)
    if any((base, key, model)) and (not all((base, key, model)) or not endpoint(base, "http", "https")
                                  or base.endswith("/chat/completions") or not key.isascii()):
        raise ValueError("请完整填写模型配置。基础地址应以 /v1 等路径结尾。")
    return base, key, model


def test_connection(data):
    base, key, model = model_config(data)
    if not base:
        raise ValueError("请先填写 API 基础地址、模型名和密钥。")
    payload = {"model": model, "messages": [{"role": "user", "content": "Reply with OK."}], "max_tokens": 32}
    request = Request(base + "/chat/completions", json.dumps(payload).encode(),
                      {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=12) as response:
            result = json.loads(response.read(65537))
            if not isinstance(result, dict) or not result.get("choices"):
                raise ValueError("模型服务返回了无法识别的结果。")
    except HTTPError as exc:
        raise ValueError("模型服务拒绝了测试请求（HTTP %d）。请核对地址、模型和密钥。" % exc.code) from None
    except (OSError, URLError, json.JSONDecodeError, UnicodeError):
        raise ValueError("模型连接测试失败。请检查地址和网络。") from None
    return {"message": "模型连接成功"}


def validate(data):
    user = field(data, "username", 48) or "admin"
    password = field(data, "password", 128)
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,48}", user):
        raise ValueError("管理员账号只能用字母、数字、点、下划线和短横线。")
    if len(password) < 12 or password[0] in "\"'" or password[-1] in "\"'":
        raise ValueError("请设置至少 12 位的管理员密码，首尾使用普通字符。")
    try:
        port = int(data.get("port", "5000"))
        if not 1024 <= port <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Web 端口应为 1024 到 65535。") from None
    base, key, model = model_config(data)
    onebot, token = field(data, "onebot_url", 255), field(data, "onebot_token", 255)
    if (onebot and not endpoint(onebot, "ws", "wss")) or (token and not onebot):
        raise ValueError("OneBot 请填写本机 ws 地址或远程 wss 地址。")
    native = data.get("native_config")
    if native is not None:
        from desktop.qq_native.transport import parse_config

        if onebot or not isinstance(native, dict):
            raise ValueError("请选择原生 QQ 或外部 OneBot 其中一种。")
        try:
            parse_config(native)
        except (TypeError, ValueError, OSError):
            raise ValueError("原生 QQ 配置未通过校验，请检查账号、会话和控件配置。") from None
    name = field(data, "name", 48) or "QQ AI 助手"
    overrides = {
        "BOT_DISPLAY_NAME": name,
        "BOT_SELF_NAME": name,
        "BOT_PERSONA_NAME": name,
        "DATA_DIR": "./data",
        "WEB_HOST": LOOPBACK,
        "WEB_PORT": str(port),
        "ONEBOT_ENABLED": "1" if onebot or native is not None else "0",
        "ONEBOT_WS": onebot,
        "ONEBOT_ACCESS_TOKEN": token,
        "QQ_DRY_RUN": "0" if onebot or native is not None else "1",
        "LLM_TEXT_BASE_URL": base,
        "LLM_TEXT_API_KEY": key,
        "LLM_TEXT_MODEL": model,
    }
    if native is not None:
        overrides.update(ONEBOT_BACKEND_MODE="native", QQ_NATIVE_CONFIG="")
    plan = topology.validate(data.get("deployment", {}))
    return argparse.Namespace(admin_user=user, admin_password=password, port=port, native=native, plan=plan), overrides


def configured_port(path):
    values = read_env(path)
    if values.get("WEB_HOST", LOOPBACK) not in (LOOPBACK, "localhost"):
        raise ValueError("现有实例的 Web 绑定地址需要用原部署方式启动。")
    port = int(values.get("WEB_PORT", "5000"))
    if not 1024 <= port <= 65535:
        raise ValueError("现有配置的 Web 端口不在支持范围内。")
    return port


def check_port(port):
    try:
        with socket.socket() as sock:
            sock.bind((LOOPBACK, port))
    except OSError:
        raise ValueError("此 Web 端口已被占用，请选择另一个端口。") from None


class Installation:
    def __init__(self, bootstrap):
        self.bootstrap = bootstrap
        self.cfg = bootstrap.ROOT / "config.env"
        self.lock = Lock()
        self.state = {"phase": "ready", "message": "等待开始", "chat": "", "console": ""}

    def report(self, message):
        with self.lock:
            self.state["message"] = message

    def status(self):
        with self.lock:
            existing = self.cfg.is_file()
            plan = None
            if existing:
                try:
                    folder = data_path(self.bootstrap.ROOT, read_env(self.cfg))
                    plan, _ = topology.load(folder)
                except (OSError, UnicodeError):
                    pass
            return {**self.state, "existing": existing, "plan": plan}

    def start(self, data):
        with self.lock:
            if self.state["phase"] in ("running", "stopping"):
                raise ValueError("安装任务已提交。")
            if self.cfg.is_file():
                port = configured_port(self.cfg)
                setup_data, overrides = None, {}
            else:
                setup_data, overrides = validate(data)
                port = setup_data.port
                if setup_data.plan["role"] == "primary":
                    check_port(port)
            self.state = {"phase": "running", "message": "正在检查安装目录", "chat": "", "console": ""}
            Thread(target=self.install, args=(setup_data, overrides, port), daemon=False).start()

    def stop(self):
        with self.lock:
            if self.state["phase"] in {"running", "stopping"} or not self.cfg.is_file():
                raise ValueError("暂无可停止的后台，或已有任务正在执行。")
            folder = data_path(self.bootstrap.ROOT, read_env(self.cfg))
            if not local_ready(folder, configured_port(self.cfg)):
                raise ValueError("未找到这个目录启动且可验证的后台。")
            self.state.update(phase="stopping", message="正在等待后台保存状态并退出")
            Thread(target=self.finish_stop, args=(folder,), daemon=False).start()

    def finish_stop(self, folder):
        try:
            self.bootstrap.stop_stack(folder)
            self.finish("ready", "后台已停止，再次启动会沿用原配置。")
        except (OSError, ValueError):
            self.finish("failed", "未能确认后台停止，请查看 logs/。")

    def finish(self, phase, message, **urls):
        with self.lock:
            self.state.update(phase=phase, message=message, chat="", console="", deployment="")
            self.state.update(urls)

    def install(self, args, overrides, port):
        installation_lock = self.bootstrap.ROOT / "logs" / ".setup"
        acquired = False
        try:
            installation_lock.mkdir(parents=True, exist_ok=True)
            acquired, _ = acquire_lock(installation_lock)
            if not acquired:
                raise ValueError("这个目录已有另一个安装向导在运行。")
            if args is not None and self.cfg.is_file():
                raise ValueError("配置已由另一个窗口创建，请重新打开向导。")
            cfg = read_env(self.cfg) if self.cfg.is_file() else overrides
            folder = data_path(self.bootstrap.ROOT, cfg)
            plan = args.plan if args is not None else topology.load(folder)[0]
            standby = plan["role"] == "standby"
            if args is not None or not local_ready(folder, port):
                if not standby:
                    check_port(port)
                if self.bootstrap.portable_runtime():
                    self.report("正在使用安装包自带的 Python 后台")
                else:
                    self.bootstrap.ensure_venv(False, self.report)
                if args is not None:
                    folder.mkdir(parents=True, exist_ok=True)
                    if args.native is not None:
                        path = folder / "qq_native" / "config.json"
                        path.parent.mkdir(mode=0o700, exist_ok=True)
                        if not path.is_file():
                            self.bootstrap.write_config(path, json.dumps(args.native, ensure_ascii=False) + "\n")
                        elif json.loads(path.read_text(encoding="utf-8")) != args.native:
                            raise ValueError("安装目录已有另一份原生 QQ 配置，请先核对。")
                    topology.save(folder, plan)
                    _, created, _ = self.bootstrap.gen_config(args, overrides=overrides, report=self.report)
                    if not created:
                        raise ValueError("配置已由其他窗口创建，请重新打开安装向导。")
                folder = self.bootstrap.ensure_data()
                if standby:
                    self.finish("prepared", "备节点配置已保存，后台保持待命。请下载拓扑指南。")
                    return
                child = self.bootstrap.start_stack(self.report)
                self.report("正在等待本实例的启动回执")
                wait_ready(folder, port, child)
            if args is not None and all(cfg.get(key) for key in ("LLM_TEXT_BASE_URL", "LLM_TEXT_MODEL", "LLM_TEXT_API_KEY")):
                (folder / ".setup_complete").touch(exist_ok=True)
            address = f"http://{LOOPBACK}:{port}"
            self.finish("done", "已验证本机 Web 后台。QQ 和模型状态请在登录后查看。",
                        chat=address + "/admin/chat", console=address + "/admin/dashboard",
                        deployment=address + "/admin/deployment")
        except subprocess.TimeoutExpired:
            self.finish("failed", "准备运行环境超时，检查网络后可重试。")
        except (Exception, SystemExit) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "安装失败，请检查终端输出和目录权限。"
            if isinstance(exc, SystemExit):
                reason = str(exc)
                if reason.startswith("venv"):
                    message = "创建 Python 环境失败。Linux 请确认已安装 python3-venv。"
                elif reason.startswith("依赖"):
                    message = "安装 Python 依赖失败，请检查软件源是否可达。"
            print(message, flush=True)
            self.finish("failed", message)
        finally:
            if acquired:
                release_lock(installation_lock)


def run_wizard(bootstrap, args):
    installer = Installation(bootstrap)
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, data, kind="application/json; charset=utf-8"):
            body = json.dumps(data, ensure_ascii=False).encode() if isinstance(data, dict) else data
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                             "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, require_token=False):
            host = f"{LOOPBACK}:{self.server.server_port}"
            origin = self.headers.get("Origin")
            valid = self.headers.get("Host") == host and (not origin or origin == "http://" + host)
            if require_token:
                supplied = self.headers.get("X-Setup-Token", "")
                valid = valid and supplied.isascii() and hmac.compare_digest(supplied, token)
            if not valid:
                self.respond(403, {"error": "请使用终端显示的本机安装链接。"})
            return valid

        def do_GET(self):
            if not self.allowed(require_token=self.path != "/"):
                return
            if self.path == "/":
                html = PAGE.read_text(encoding="utf-8").replace("<!-- TOPOLOGY_FORM -->", TOPOLOGY_FORM.read_text(encoding="utf-8"))
                self.respond(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/api/status":
                self.respond(200, installer.status())
            else:
                self.respond(404, {"error": "页面不存在"})

        def do_POST(self):
            if not self.allowed(require_token=True):
                return
            if self.path not in {"/api/install", "/api/test-model", "/api/topology", "/api/stop"}:
                self.respond(404, {"error": "页面不存在"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 65536 or self.headers.get_content_type() != "application/json":
                    raise ValueError("请求格式无效。")
                self.connection.settimeout(5)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("请求格式无效。")
                if self.path == "/api/test-model":
                    self.respond(200, test_connection(data))
                elif self.path == "/api/topology":
                    self.respond(200, topology.archive(data), "application/zip")
                elif self.path == "/api/stop":
                    installer.stop()
                    self.respond(202, installer.status())
                else:
                    installer.start(data)
                    self.respond(202, installer.status())
            except (json.JSONDecodeError, UnicodeError):
                self.respond(400, {"error": "请求格式无效。"})
            except (OSError, ValueError) as exc:
                self.respond(400, {"error": str(exc) if isinstance(exc, ValueError) else "无法读取当前配置。"})

        def log_message(self, *_):
            pass

    if not 1024 <= args.wizard_port <= 65535 and args.wizard_port != 0:
        raise SystemExit("安装向导端口须为 0（自动分配）或 1024 到 65535。")
    try:
        server = ThreadingHTTPServer((LOOPBACK, args.wizard_port), Handler)
    except OSError:
        raise SystemExit("安装向导端口已被占用。请通过 --wizard-port 指定另一个本机端口。") from None
    with server:
        url = f"http://{LOOPBACK}:{server.server_port}/#{token}"
        print("在运行此脚本的电脑上打开部署向导\n" + url, flush=True)
        if not args.no_browser and not webbrowser.open(url):
            print("浏览器未自动打开，请使用上方链接。", flush=True)
            if os.name == "nt":
                from ctypes import windll
                Thread(target=windll.user32.MessageBoxW,
                       args=(0, "请在浏览器打开这个本机链接：\n" + url, "QingyiPersonal", 0), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
