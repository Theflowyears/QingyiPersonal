"""Connection checks shared by the installer and the authenticated setup page."""

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from bot.model_endpoint import chat_endpoint
from .startup import NoRedirect, endpoint


def model_base(value):
    base = value.rstrip("/")
    if base and (any(c.isspace() for c in base) or not endpoint(base, "http", "https")):
        raise ValueError("请填写供应商提供的 HTTPS 地址，或本机模型的 HTTP 地址。")
    return base


def auth_value(value):
    if not isinstance(value, str) or len(value) > 512 or (value and (
        not re.fullmatch(r"[!-~]+", value) or value[0] in "\"'" or value[-1] in "\"'"
    )):
        raise ValueError("请检查密钥或访问令牌是否含有空格、引号或换行。")
    return value


def model_request(url, key, payload=None, opener=None):
    auth_value(key)
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Authorization": "Bearer " + key} if key else {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    request = Request(url, data=data, headers=headers)
    try:
        with opener.open(request, timeout=12) as response:
            raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError("供应商响应超出测试读取上限。")
        value = json.loads(raw)
    except HTTPError as exc:
        hints = {
            401: "密钥无效或已撤销", 403: "密钥没有模型访问权限",
            404: "接口路径或模型 ID 有误", 429: "触发用量限制或账户额度不足",
        }
        raise ValueError(f"HTTP {exc.code} · " + hints.get(exc.code, "请检查供应商的接口与账户状态")) from None
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("无法读取供应商响应。请检查网络、地址与接口格式。") from None
    if not isinstance(value, dict):
        raise ValueError("供应商返回了无法识别的结果。")
    return value


def list_models(base, key):
    if not base or not key:
        raise ValueError("请先填写基础地址和 API 密钥。")
    url = chat_endpoint(base).removesuffix("/chat/completions") + "/models"
    rows = model_request(url, key).get("data")
    if not isinstance(rows, list):
        raise ValueError("供应商没有提供可读取的模型列表。请从其控制台复制模型 ID。")
    models = sorted({row["id"] for row in rows if isinstance(row, dict)
                     and isinstance(row.get("id"), str) and re.fullmatch(r"[^\s<>]{1,160}", row["id"])})
    return models[:200]


def parse_napcat(config):
    network = config.get("network") if isinstance(config, dict) else None
    rows = network.get("websocketServers") if isinstance(network, dict) else None
    if not isinstance(rows, list):
        raise ValueError("请导入 NapCat 的 onebot11 JSON 配置。")
    found = []
    for row in rows[:16]:
        if not isinstance(row, dict) or row.get("enable") is not True:
            continue
        port = row.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            continue
        host = row.get("host", "127.0.0.1")
        if host not in ("127.0.0.1", "localhost", "0.0.0.0", "::", "::1", ""):
            continue
        try:
            token = auth_value(row.get("token", ""))
        except ValueError:
            continue
        address = "[::1]" if host in ("::", "::1") else "127.0.0.1"
        found.append((f"ws://{address}:{port}", token, "NapCat 配置", "napcat"))
    if not found:
        raise ValueError("配置里没有已启用的本机 WebSocket 服务端。请在网关中启用正向 WebSocket。")
    return found


def _unique_paths(raw_paths):
    seen = set()
    ordered = []
    for folder in raw_paths:
        if not folder:
            continue
        try:
            key = os.path.normcase(str(folder.resolve()))
        except OSError:
            key = os.path.normcase(str(folder))
        if key not in seen:
            seen.add(key)
            ordered.append(folder)
    return ordered


def local_connections(config_path):
    base = config_path.parent
    paths = [
        base / "data" / "napcat" / "config",
        base / "NapCat" / "config",
        base / "napcat" / "config",
        base / "config",
        base.parent / "NapCat" / "config",
        base.parent / "napcat" / "config",
    ]
    if os.getenv("NAPCAT_CONFIG_DIR"):
        paths.insert(0, Path(os.environ["NAPCAT_CONFIG_DIR"]))
    if os.name == "nt":
        local_app = os.getenv("LOCALAPPDATA", "")
        if local_app:
            paths.extend([Path(local_app) / "NapCat" / "config", Path(local_app) / "NapCatQQ" / "config"])
        desktop = Path.home() / "Desktop"
        try:
            if desktop.is_dir():
                for child in sorted(desktop.glob("NapCat*"))[:4]:
                    if not child.is_symlink():
                        paths.append(child / "config")
        except OSError:
            pass
    else:
        paths.extend([Path("/opt/napcat/config"), Path.home() / "napcat" / "config"])
    configs = []
    for folder in _unique_paths(paths):
        try:
            if not folder.is_dir() or folder.is_symlink():
                continue
            files = sorted(folder.glob("onebot11*.json"))[:12]
            for file in files:
                if file.is_symlink():
                    continue
                try:
                    with file.open("rb") as stream:
                        configs.extend(parse_napcat(json.loads(stream.read(65537))))
                except (OSError, ValueError):
                    continue
        except OSError:
            continue
    configured = {url for url, _, _, _ in configs}
    for port in (3001, 3000, 6700, 8080):
        candidate_url = f"ws://127.0.0.1:{port}"
        if candidate_url not in configured and listening(candidate_url):
            source_label = "本机常用端口" if port == 3001 else f"本机监听端口 {port}"
            configs.append((candidate_url, "", source_label, "auto"))
    return list(dict.fromkeys(configs))[:12]


def listening(url, timeout=0.15):
    parsed = urlsplit(url)
    try:
        with socket.create_connection((parsed.hostname, parsed.port), timeout=timeout):
            return True
    except OSError:
        return False


def candidate_id(candidate, secret):
    return hmac.new(secret, json.dumps(candidate).encode(), hashlib.sha256).hexdigest()


def candidates(config_path, secret):
    return [{"id": candidate_id(item, secret), "address": item[0],
             "has_token": bool(item[1]), "source": item[2],
             "listening": listening(item[0])}
            for item in local_connections(config_path)]


def import_options(data):
    return {"options": [{"id": index, "address": item[0], "has_token": bool(item[1])}
                        for index, item in enumerate(parse_napcat(data.get("onebot_config")))]}


def select_connection(data, config_path, secret):
    ref = data.get("candidate", "")
    if ref:
        for item in local_connections(config_path):
            if isinstance(ref, str) and ref.isascii() and hmac.compare_digest(ref, candidate_id(item, secret)):
                return item[0], item[1], item[3]
        raise ValueError("本机网关配置已变化，请重新查找。")
    imported = data.get("onebot_config")
    if imported is not None:
        options = parse_napcat(imported)
        index = data.get("onebot_config_index", 0)
        if type(index) is not int or not 0 <= index < len(options) or (len(options) > 1 and "onebot_config_index" not in data):
            raise ValueError("该配置有多个服务端，请选择要连接的一项。")
        url, token, _, mode = options[index]
        return url, token, mode
    url = data.get("onebot_url", "")
    token = auth_value(data.get("onebot_token", ""))
    if not isinstance(url, str) or len(url) > 255 or (url and (any(c.isspace() for c in url) or not endpoint(url, "ws", "wss"))) or (token and not url):
        raise ValueError("请填写本机 ws:// 地址或远程 wss:// 地址。")
    return url, token, "auto"


def probe_onebot(url, token):
    # The sync client keeps this probe on the exact supplied URL and doesn't follow redirects.
    from websockets.exceptions import InvalidStatus, WebSocketException
    from websockets.sync.client import connect

    if not url or not endpoint(url, "ws", "wss"):
        return {
            "state": "missing",
            "message": "请先选择一个 QQ 网关。",
            "hint": "如果是第一次使用，可先选择「网页私聊」体验聊天，或按下方 NapCat 零基础指引配置 127.0.0.1:3001。",
        }
    headers = {"Authorization": "Bearer " + auth_value(token)} if token else None
    try:
        with connect(url, proxy=None, additional_headers=headers, open_timeout=3,
                     close_timeout=0.3, ping_interval=None, max_size=65536) as ws:
            for action in ("get_login_info", "get_version_info"):
                echo = secrets.token_hex(12)
                ws.send(json.dumps({"action": action, "params": {}, "echo": echo}))
                until = monotonic() + 1.5
                while monotonic() < until:
                    try:
                        packet = json.loads(ws.recv(timeout=max(0, until - monotonic())))
                    except (ValueError, UnicodeError):
                        continue
                    except TimeoutError:
                        break
                    if not isinstance(packet, dict) or packet.get("echo") != echo:
                        continue
                    info = packet.get("data")
                    if packet.get("status") == "ok" and isinstance(info, dict):
                        if action == "get_login_info" and str(info.get("user_id", "")).isdigit():
                            return {
                                "state": "online",
                                "message": "已核验 QQ 登录，可接入。",
                                "account_tail": str(info["user_id"])[-4:],
                                "hint": "网关与手机 QQ 均在线，可以保存并启动后台。",
                            }
                        if action == "get_version_info" and (info.get("protocol_version") or info.get("app_name")):
                            return {
                                "state": "login",
                                "message": "网关已连接，请在网关中用手机 QQ 确认登录。",
                                "hint": "打开 NapCat WebUI（默认 http://127.0.0.1:6099/webui）扫描二维码完成登录。",
                            }
                    break
    except InvalidStatus as exc:
        if exc.response.status_code in (401, 403):
            return {
                "state": "auth",
                "message": "网关要求正确的访问令牌（HTTP %s）。可导入 onebot11.json 自动填写。" % exc.response.status_code,
                "hint": "请检查 NapCat 里的 Token 与此处填写是否完全一致（注意不要多出空格）。",
            }
        return {
            "state": "unreachable",
            "message": "网关拒绝了 WebSocket 握手（HTTP %s）。" % exc.response.status_code,
            "hint": "请确认填写的是「WebSocket 服务器（正向）」端口，而不是 WebUI 端口（6099）或 HTTP 端口。",
        }
    except ConnectionRefusedError:
        return {
            "state": "unreachable",
            "message": "端口未开启连接（Connection Refused）。请先启动 NapCat 网关。",
            "hint": "在 NapCat 网络配置中创建「WebSocket 服务器」（注意不是客户端），开启开关并核对端口号（常用 3001）。",
        }
    except TimeoutError:
        return {
            "state": "unreachable",
            "message": "连接网关超时，未在预期时间内收到响应。",
            "hint": "请确认网关正在运行；若连远程服务器，请检查防火墙与 wss:// 反代配置。",
        }
    except (OSError, WebSocketException):
        pass
    return {
        "state": "unreachable",
        "message": "未得到 OneBot v11 协议响应。请确认网关已开启「正向 WebSocket 服务器」后重试。",
        "hint": "常见原因：① 误选成 WebSocket 客户端 ② 端口写成了 6099 WebUI ③ 开启了加密但使用了 ws://。",
    }


def napcat_docker_status():
    """Read-only inspection of Docker CLI and any existing `napcat` container."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return {"docker_available": False, "napcat_container": "missing", "detail": "未检测到 docker 命令"}
    try:
        probe = subprocess.run([docker_bin, "ps", "-a", "--format", "{{.Names}}"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        if probe.returncode != 0:
            return {"docker_available": False, "napcat_container": "missing",
                    "detail": "Docker 服务未启动或当前用户无权访问 Docker"}
        names = (probe.stdout or "").split()
        if "napcat" not in names:
            return {"docker_available": True, "napcat_container": "missing", "detail": "尚未创建 napcat 容器"}
        state_res = subprocess.run([docker_bin, "inspect", "-f", "{{.State.Running}}", "napcat"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        running = (state_res.stdout or "").strip().lower() == "true"
        return {
            "docker_available": True,
            "napcat_container": "running" if running else "stopped",
            "detail": "napcat 容器运行中" if running else "napcat 容器已存在（未运行）",
        }
    except (OSError, subprocess.SubprocessError):
        return {"docker_available": False, "napcat_container": "missing", "detail": "无法检查 Docker 状态"}


if __name__ == "__main__":
    address, token = json.load(sys.stdin)
    print(json.dumps(probe_onebot(address, token), ensure_ascii=True))
