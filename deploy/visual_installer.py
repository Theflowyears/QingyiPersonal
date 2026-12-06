"""Loopback-only bootstrap for the Windows and Linux release package."""

import argparse
import hmac
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from threading import Lock, Thread
from urllib.request import ProxyHandler, build_opener
import webbrowser

from bot.launcher_lock import acquire_lock, release_lock
from .startup import NoRedirect, data_path, local_ready, read_env, wait_ready
from . import topology
from . import setup_connections as connections


PAGE = Path(__file__).with_suffix(".html")
TOPOLOGY_FORM = PAGE.with_name("topology_form.html")
CONNECTION_FORM = PAGE.with_name("connection_form.html")
LOOPBACK = "127.0.0.1"


def field(data, name, limit):
    raw = data.get(name, "")
    if not isinstance(raw, str) or len(raw) > limit or any(ord(c) < 32 for c in raw):
        raise ValueError("请检查输入长度与格式。")
    return raw.strip()


def model_config(data):
    base = connections.model_base(field(data, "model_url", 255))
    key = connections.auth_value(field(data, "model_key", 255))
    model = field(data, "model_name", 160)
    if any((base, key, model)) and not all((base, key, model)):
        raise ValueError("请填齐基础地址、模型 ID 和密钥，或清空该组配置，稍后在后台填写。")
    return base, key, model


def test_connection(data):
    base, key, model = model_config(data)
    if not base:
        raise ValueError("请先填写 API 基础地址、模型名和密钥。")
    payload = {"model": model, "messages": [{"role": "user", "content": "Reply with OK."}], "max_tokens": 32}
    result = connections.model_request(connections.chat_endpoint(base), key, payload,
                                       build_opener(ProxyHandler({}), NoRedirect()))
    if not result.get("choices"):
        raise ValueError("模型服务没有返回可用回复，请检查模型 ID。")
    return {"message": "模型连接成功"}


def validate(data, selected=None):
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
    onebot, token, backend = selected or connections.select_connection(data, Path("config.env"), b"")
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
    if backend == "napcat":
        overrides["ONEBOT_BACKEND_MODE"] = backend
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
    def __init__(self, bootstrap, headless=False):
        self.bootstrap = bootstrap
        self.headless = bool(headless)
        self.cfg = bootstrap.ROOT / "config.env"
        self.selection_secret = secrets.token_bytes(32)
        self.verified_model = None
        self.lock = Lock()
        self.state = {"phase": "ready", "message": "等待开始", "chat": "", "console": ""}

    def selected(self, data):
        return connections.select_connection(data, self.cfg, self.selection_secret)

    def check_model(self, data):
        result = test_connection(data)
        self.verified_model = sha256(json.dumps(model_config(data)).encode()).digest()
        return result

    def test_qq(self, selected):
        url, token, _ = selected
        if self.bootstrap.portable_runtime():
            return connections.probe_onebot(url, token)
        interpreter = self.bootstrap.py_in_venv()
        if not Path(interpreter).is_file():
            return {"state": "setup", "message": "安装时会准备运行环境并自动核验这个网关。"}
        try:
            result = subprocess.run([interpreter, "-X", "utf8", "-m", "deploy.setup_connections"],
                                    cwd=self.bootstrap.ROOT, input=json.dumps([url, token]),
                                    capture_output=True, encoding="utf-8", timeout=12)
            if result.returncode == 0:
                return json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        return {"state": "unreachable", "message": "暂时无法核验网关，请检查运行环境和网关状态。"}

    def report(self, message):
        with self.lock:
            self.state["message"] = message

    def napcat_env(self):
        info = connections.napcat_docker_status()
        cfg = read_env(self.cfg) if self.cfg.is_file() else {}
        folder = data_path(self.bootstrap.ROOT, cfg)
        mac_file = folder / "napcat_mac.txt"
        mac_preview = ""
        try:
            if mac_file.is_file():
                mac_preview = mac_file.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        return {
            **info,
            "platform": "windows" if os.name == "nt" else "linux",
            "headless": self.headless,
            "mac_preview": mac_preview,
            "webui_url": "http://127.0.0.1:6099/webui",
        }

    def launch_napcat_docker(self):
        info = connections.napcat_docker_status()
        if not info["docker_available"]:
            return {
                "ok": False,
                "state": "no_docker",
                "message": info["detail"] + "。请先安装并启动 Docker，或在本机直接运行 NapCat 客户端。",
                "install_hint": "curl -fsSL https://get.docker.com | sh && sudo systemctl enable --now docker",
            }
        if info["napcat_container"] == "running":
            return {
                "ok": True,
                "state": "exists_running",
                "webui_url": "http://127.0.0.1:6099/webui",
                "message": "检测到已有运行中的 NapCat 容器（保持原样不重启以保护 QQ 登录态），请点击「重新查找」接入。",
            }
        if info["napcat_container"] == "stopped":
            return {
                "ok": True,
                "state": "exists_stopped",
                "webui_url": "http://127.0.0.1:6099/webui",
                "message": "检测到已存在的 napcat 容器当前未运行（避免自动重建覆盖登录态）。请执行 docker start napcat 后点击「重新查找」。",
            }
        folder = self.bootstrap.ensure_data()
        nc_root = folder / "napcat"
        for sub in ("qq", "config", "plugins"):
            (nc_root / sub).mkdir(parents=True, exist_ok=True)
        existing_cfg = sorted((nc_root / "config").glob("onebot11*.json"))
        if not existing_cfg:
            ws_token = secrets.token_hex(12)
            cfg_payload = {
                "network": {
                    "httpServers": [],
                    "httpClients": [],
                    "websocketServers": [{
                        "name": "QingyiOneBot",
                        "enable": True,
                        "host": "0.0.0.0",
                        "port": 3001,
                        "messagePostFormat": "array",
                        "reportSelfMessage": False,
                        "enableForcePushEvent": True,
                        "debug": False,
                        "heartInterval": 30000,
                        "token": ws_token,
                    }],
                    "websocketClients": [],
                },
                "musicSignUrl": "",
                "enableLocalFile2Url": False,
                "parseMultMsg": False,
            }
            (nc_root / "config" / "onebot11.json").write_text(
                json.dumps(cfg_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        mac = self.bootstrap.napcat_mac()
        cmd = [
            "docker", "run", "-d", "--name", "napcat", "--mac-address", mac,
            "-p", "127.0.0.1:3001:3001", "-p", "127.0.0.1:6099:6099",
            "-v", f"{(nc_root / 'qq').resolve()}:/app/.config/QQ",
            "-v", f"{(nc_root / 'config').resolve()}:/app/napcat/config",
            "-v", f"{(nc_root / 'plugins').resolve()}:/app/napcat/plugins",
            "-e", "NAPCAT_UID=1000", "-e", "NAPCAT_GID=1000",
            "--restart", "unless-stopped",
            "mlikiowa/napcat-docker:latest",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "state": "timeout",
                "message": "拉取或启动 NapCat 镜像超时（网络较慢），请复制命令在终端手动执行。",
                "manual_cmd": f"docker run -d --name napcat --mac-address {mac} -p 127.0.0.1:3001:3001 -p 127.0.0.1:6099:6099 --restart unless-stopped mlikiowa/napcat-docker:latest",
            }
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-260:]
            return {
                "ok": False,
                "state": "error",
                "message": "NapCat 容器创建失败：" + (tail or "请检查 Docker 权限或镜像源。"),
            }
        return {
            "ok": True,
            "state": "created",
            "mac": mac,
            "webui_url": "http://127.0.0.1:6099/webui",
            "message": "NapCat 容器已创建并自动配置 127.0.0.1:3001 正向 WebSocket！请先打开 WebUI 扫码登录 QQ，再点击「重新查找」。",
        }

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
            return {
                **self.state,
                "existing": existing,
                "plan": plan,
                "platform": "windows" if os.name == "nt" else "linux",
                "headless": self.headless,
            }

    def start(self, data):
        with self.lock:
            if self.state["phase"] in ("running", "stopping"):
                raise ValueError("安装任务已提交。")
            if self.cfg.is_file():
                port = configured_port(self.cfg)
                setup_data, overrides = None, {}
            else:
                selection = self.selected(data)
                if data.get("qq_mode") in ("auto", "import", "advanced") and not selection[0]:
                    raise ValueError("请选中一个网关，或选择先用网页私聊。")
                setup_data, overrides = validate(data, selection)
                port = setup_data.port
                if setup_data.plan["role"] == "primary":
                    check_port(port)
            self.state = {"phase": "running", "message": "正在检查安装目录", "chat": "", "console": ""}
            Thread(target=self.install, args=(setup_data, overrides, port), daemon=False).start()

    def stop(self, restart=False):
        with self.lock:
            if self.state["phase"] in {"running", "stopping"} or not self.cfg.is_file():
                raise ValueError("暂无可停止的后台，或已有任务正在执行。")
            folder = data_path(self.bootstrap.ROOT, read_env(self.cfg))
            port = configured_port(self.cfg)
            if not local_ready(folder, port):
                raise ValueError("未找到这个目录启动且可验证的后台。")
            self.state.update(phase="stopping", message="正在等待本实例后台退出")
            Thread(target=self.finish_stop, args=(folder, port, restart), daemon=False).start()

    def finish_stop(self, folder, port, restart):
        try:
            self.bootstrap.stop_stack(folder)
            if restart:
                self.install(None, {}, port)
            else:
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
            if args is not None and not standby and cfg.get("LLM_TEXT_BASE_URL"):
                model = {f"model_{field}": cfg[key] for field, key in (
                    ("url", "LLM_TEXT_BASE_URL"), ("key", "LLM_TEXT_API_KEY"), ("name", "LLM_TEXT_MODEL"))}
                fingerprint = sha256(json.dumps(model_config(model)).encode()).digest()
                if fingerprint != self.verified_model:
                    self.report("正在验证文本模型")
                    self.check_model(model)
            if args is not None or not local_ready(folder, port):
                if not standby:
                    check_port(port)
                if self.bootstrap.portable_runtime():
                    self.report("正在使用安装包自带的 Python 后台")
                else:
                    self.bootstrap.ensure_venv(False, self.report)
                if args is not None:
                    if overrides.get("ONEBOT_WS") and not standby:
                        self.report("正在验证 QQ 网关与登录状态")
                        probe = self.test_qq((overrides["ONEBOT_WS"], overrides["ONEBOT_ACCESS_TOKEN"], ""))
                        if probe["state"] not in {"online", "login"}:
                            raise ValueError(probe["message"])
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
            if args is not None and not standby and cfg.get("LLM_TEXT_BASE_URL"):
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
                    message = "创建 Python 环境失败。Linux 请确认已安装 python3-venv。Windows 可使用内置运行环境的 EXE。"
                elif reason.startswith("依赖"):
                    message = reason
            print(message, flush=True)
            self.finish("failed", message)
        finally:
            if acquired:
                release_lock(installation_lock)


def run_wizard(bootstrap, args):
    installer = Installation(bootstrap, headless=bool(getattr(args, "no_browser", False)))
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
                html = html.replace("<!-- CONNECTION_FORM -->", CONNECTION_FORM.read_text(encoding="utf-8"))
                self.respond(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/api/status":
                self.respond(200, installer.status())
            elif self.path == "/api/qq-candidates":
                self.respond(200, {"candidates": connections.candidates(installer.cfg, installer.selection_secret)})
            elif self.path == "/api/napcat-env":
                self.respond(200, installer.napcat_env())
            else:
                self.respond(404, {"error": "页面不存在"})

        def do_POST(self):
            if not self.allowed(require_token=True):
                return
            if self.path not in {"/api/install", "/api/test-model", "/api/models", "/api/test-qq",
                                 "/api/qq-import", "/api/napcat-docker", "/api/topology", "/api/stop", "/api/restart"}:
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
                    self.respond(200, installer.check_model(data))
                elif self.path == "/api/models":
                    self.respond(200, {"models": connections.list_models(
                        connections.model_base(field(data, "model_url", 255)), field(data, "model_key", 255))})
                elif self.path == "/api/test-qq":
                    self.respond(200, installer.test_qq(installer.selected(data)))
                elif self.path == "/api/qq-import":
                    self.respond(200, connections.import_options(data))
                elif self.path == "/api/napcat-docker":
                    self.respond(200, installer.launch_napcat_docker())
                elif self.path == "/api/topology":
                    self.respond(200, topology.archive(data), "application/zip")
                elif self.path in {"/api/stop", "/api/restart"}:
                    installer.stop(restart=self.path == "/api/restart")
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
