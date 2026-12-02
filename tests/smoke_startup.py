"""Cold-start and restart a disposable package against a loopback model fixture."""

import argparse
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
from queue import Queue
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from zipfile import ZipFile
from websockets.exceptions import ConnectionClosed

PASSWORD = "synthetic-ui-admin-password"
API_KEY = "synthetic-ui-model-key"
QQ_TOKEN = "synthetic-ui-onebot-token"


class Model(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/v1/models" or self.headers.get("Authorization") != "Bearer " + API_KEY:
            self.send_error(403)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"startup-fixture"}]}')

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if (self.path != "/v1/chat/completions" or self.headers.get("Authorization") != "Bearer " + API_KEY
                or payload.get("model") != "startup-fixture"):
            self.send_error(403)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"choices":[{"message":{"role":"assistant","content":"OK"}}]}')

    def log_message(self, *_):
        pass


def wizard_url(child):
    lines = Queue()

    def read():
        for line in child.stdout:
            lines.put(line.strip())

    Thread(target=read, daemon=True).start()
    while True:
        line = lines.get(timeout=15)
        if line.startswith("http://127.0.0.1:"):
            return line.split("/#")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_phase(api, expected, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = api("/api/status")
        if state["phase"] == expected:
            return state
        if state["phase"] == "failed":
            raise RuntimeError(state["message"])
        time.sleep(0.5)
    raise RuntimeError("Timeout waiting for phase " + expected)


def onebot_fixture(ws):
    if ws.request.headers.get("Authorization") != "Bearer " + QQ_TOKEN:
        return
    try:
        for raw in ws:
            request = json.loads(raw)
            data = {
                "get_login_info": {"user_id": 98765001, "nickname": "Package fixture"},
                "get_version_info": {"app_name": "fixture", "protocol_version": "11"},
                "get_status": {"online": True, "good": True},
            }.get(request.get("action"), {})
            ws.send(json.dumps({"status": "ok", "retcode": 0, "data": data, "echo": request.get("echo")}))
    except ConnectionClosed:
        # On restart the runtime can exit before a closing WebSocket frame arrives.
        pass


def run_wizard(root, python, model_port, gateway_port):
    gateway_config = root / "NapCat" / "config" / "onebot11_fixture.json"
    gateway_config.parent.mkdir(parents=True)
    gateway_config.write_text(json.dumps({"network": {"websocketServers": [
        {"enable": True, "port": gateway_port, "token": QQ_TOKEN}
    ]}}), encoding="utf-8")
    command = [str(python), "-X", "utf8", "setup.py"]
    child = subprocess.Popen(command + ["--gui", "--no-browser", "--wizard-port", "0"],
                             cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             encoding="utf-8", env={**os.environ, "DATA_DIR": "./data"})
    folder = root / "data"

    def state_file():
        return json.loads((folder / "startup.json").read_text(encoding="utf-8"))

    try:
        url, token = wizard_url(child)
        local = build_opener(ProxyHandler({}))
        with local.open(url, timeout=5) as response:
            page = response.read()
            assert all(marker in page for marker in (b'data-deployment', b'qq-mode', b'model-provider'))
        try:
            local.open(url + "/api/status", timeout=5).close()
            raise AssertionError("Missing wizard token was accepted")
        except HTTPError as exc:
            assert exc.code == 403

        def raw(path, payload=None):
            encoded = None if payload is None else json.dumps(payload).encode()
            req = Request(url + path, data=encoded, headers={"X-Setup-Token": token, "Content-Type": "application/json"})
            with local.open(req, timeout=20) as response:
                return response.read()

        def api(path, payload=None):
            return json.loads(raw(path, payload))

        with ZipFile(BytesIO(raw("/api/topology", {"mode": "pair", "role": "standby"}))) as guide:
            assert b"WantedBy=multi-user.target" not in guide.read("qqbot.service")
        port = free_port()
        model = {"model_url": f"http://127.0.0.1:{model_port}/v1", "model_key": API_KEY, "model_name": "startup-fixture"}
        assert api("/api/models", {k: model[k] for k in ("model_url", "model_key")}) == {"models": ["startup-fixture"]}
        assert "成功" in api("/api/test-model", model)["message"]
        items = api("/api/qq-candidates")["candidates"]
        assert QQ_TOKEN not in json.dumps(items)
        candidate = next(row for row in items if row["address"] == f"ws://127.0.0.1:{gateway_port}")
        assert candidate["listening"] and candidate["has_token"]
        qq = {"qq_mode": "auto", "candidate": candidate["id"]}
        probe = api("/api/test-qq", qq)
        assert probe["state"] in {"online", "setup"}, probe
        api("/api/install", {**model, **qq, "password": PASSWORD, "port": port, "deployment": {"mode": "local"}})
        state = wait_phase(api, "done", 680)
        base = f"http://127.0.0.1:{port}"
        assert state["console"] == base + "/admin/dashboard"
        browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        credentials = urlencode({"username": "admin", "password": PASSWORD}).encode()
        browser.open(Request(base + "/admin/login", credentials), timeout=5).close()
        for path in ("/admin/dashboard", "/admin/chat", "/admin/deployment", "/admin/connections"):
            with browser.open(base + path, timeout=5) as response:
                assert response.status == 200 and response.url == base + path, path
        with browser.open(base + "/admin/api/deployment/state", timeout=5) as response:
            plan = json.load(response)
        assert plan["plan"]["mode"] == "local" and plan["recorded"]
        original = (root / "config.env").read_bytes()
        assert f"ONEBOT_WS=ws://127.0.0.1:{gateway_port}".encode() in original
        assert f"ONEBOT_ACCESS_TOKEN={QQ_TOKEN}".encode() in original
        first = state_file()["boot_id"]
        api("/api/restart", {})
        wait_phase(api, "done", 60)
        assert state_file()["boot_id"] != first
        second = state_file()["boot_id"]
        api("/api/stop", {})
        wait_phase(api, "ready", 40)
        assert state_file()["phase"] == "stopped"
        api("/api/install", {})
        wait_phase(api, "done", 60)
        assert state_file()["boot_id"] != second
        assert (root / "config.env").read_bytes() == original
        api("/api/stop", {})
        wait_phase(api, "ready", 40)
        print("cold start, model catalog, authenticated QQ discovery, console, chat, topology, stop and restart verified")
    except Exception:
        for log in (root / "logs").glob("*.log"):
            content = log.read_text(encoding="utf-8", errors="replace")[-1800:]
            for value in (PASSWORD, API_KEY, QQ_TOKEN):
                content = content.replace(value, "[fixture]")
            print(log.name, content, file=sys.stderr)
        raise
    finally:
        child.terminate()
        child.wait(timeout=15)
        child.stdout.close()
        if (folder / "startup.json").is_file():
            subprocess.run(command + ["--stop"], cwd=root, timeout=40, check=False)


def main():
    from websockets.sync.server import serve

    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--setup-zip", type=Path)
    source.add_argument("--exe", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="qingyi-startup-") as folder, \
            ThreadingHTTPServer(("127.0.0.1", 0), Model) as server, \
            serve(onebot_fixture, "127.0.0.1", 0) as onebot:
        root = Path(folder) / "首次启动 test"
        if args.exe:
            subprocess.run([str(args.exe.resolve()), "--extract-only", str(root)], check=True, timeout=90)
            python = root / "runtime" / "python.exe"
        else:
            with ZipFile(args.setup_zip) as package:
                package.extractall(folder)
            next(Path(folder).iterdir()).rename(root)
            python = Path(sys.executable)
        Thread(target=server.serve_forever, daemon=True).start()
        worker = Thread(target=onebot.serve_forever, daemon=True)
        worker.start()
        try:
            run_wizard(root, python, server.server_port, onebot.socket.getsockname()[1])
        finally:
            server.shutdown()
            onebot.shutdown()
            worker.join(timeout=5)


if __name__ == "__main__":
    main()
