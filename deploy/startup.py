"""Local bootstrap and launcher exchange an instance-scoped readiness receipt."""

import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_env(path):
    pairs = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.strip().partition("=")
        if not separator or not key.strip() or key.lstrip().startswith("#"):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        pairs[key.strip()] = value
    return pairs


def data_path(root, config):
    return (root / (config.get("DATA_DIR") or os.environ.get("DATA_DIR") or "data")).resolve()


def atomic_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name + "-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                os.replace(name, path)
                return
            except PermissionError:
                if os.name != "nt" or attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        Path(name).unlink(missing_ok=True)


def write_state(folder, state):
    atomic_text(folder / "startup.json", json.dumps(state) + "\n")


def read_state(folder):
    try:
        with (folder / "startup.json").open("rb") as reader:
            value = json.loads(reader.read(4096))
        if (isinstance(value, dict) and isinstance(value.get("phase"), str)
                and re.fullmatch(r"[0-9a-f]{32}", str(value.get("boot_id", "")))):
            return value
    except (OSError, ValueError):
        pass
    return {}


def local_ready(folder, port):
    state = read_state(folder)
    boot_id = state.get("boot_id")
    if state.get("phase") not in {"starting", "running"} or not boot_id:
        return False
    challenge = secrets.token_hex(16)
    expected = startup_proof(boot_id, challenge)
    opener = build_opener(ProxyHandler({}), NoRedirect())
    req = Request(f"http://127.0.0.1:{port}/_qingyi/startup", headers={"X-Qingyi-Challenge": challenge})
    try:
        with opener.open(req, timeout=1) as response:
            returned = response.headers.get("X-Qingyi-Proof", "")
            return response.status == 204 and returned.isascii() and hmac.compare_digest(returned, expected)
    except (OSError, URLError, HTTPError):
        return False


def startup_proof(boot_id, challenge):
    return hmac.new(boot_id.encode("ascii"), challenge.encode("ascii"), "sha256").hexdigest()


def wait_ready(folder, port, child, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if local_ready(folder, port):
            return
        if child.poll() is not None:
            stopped = read_state(folder).get("reason")
            worker = {"bot_exited": "聊天后台", "web_exited": "Web 后台"}.get(stopped, "启动器")
            raise ValueError(worker + "启动后退出，请查看安装目录 logs/。")
        time.sleep(0.4)
    raise ValueError("未收到本实例的启动回执，请查看 logs/ 后重试。")


def put_stop_request(folder, boot_id):
    atomic_text(folder / ".startup-stop", boot_id + "\n")


def stop_requested(folder, boot_id):
    try:
        with (folder / ".startup-stop").open(encoding="ascii") as reader:
            return reader.read(64).strip() == boot_id
    except (OSError, UnicodeError):
        return False


def is_loopback_host(raw_host):
    try:
        return urlsplit("//" + raw_host).hostname in {"127.0.0.1", "localhost", "::1"}
    except ValueError:
        return False


def endpoint(value, local_scheme, secure_scheme):
    try:
        url = urlsplit(value)
        return bool(url.hostname and not url.username and not url.password and not url.fragment and not url.query
                    and (url.port is None or url.port > 0)
                    and (url.scheme == secure_scheme or
                         url.scheme == local_scheme and url.hostname in ("127.0.0.1", "localhost", "::1")))
    except ValueError:
        return False
