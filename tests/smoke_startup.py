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

PASSWORD = "synthetic-ui-admin-password"
API_KEY = "synthetic-ui-model-key"


class Model(BaseHTTPRequestHandler):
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


def run_wizard(root, python, model_port):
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
            assert b'data-deployment' in response.read()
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
        assert "成功" in api("/api/test-model", model)["message"]
        api("/api/install", {**model, "password": PASSWORD, "port": port, "deployment": {"mode": "local"}})
        state = wait_phase(api, "done", 680)
        base = f"http://127.0.0.1:{port}"
        assert state["console"] == base + "/admin/dashboard"
        browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        credentials = urlencode({"username": "admin", "password": PASSWORD}).encode()
        browser.open(Request(base + "/admin/login", credentials), timeout=5).close()
        for path in ("/admin/dashboard", "/admin/chat", "/admin/deployment"):
            with browser.open(base + path, timeout=5) as response:
                assert response.status == 200 and response.url == base + path, path
        with browser.open(base + "/admin/api/deployment/state", timeout=5) as response:
            plan = json.load(response)
        assert plan["plan"]["mode"] == "local" and plan["recorded"]
        original = (root / "config.env").read_bytes()
        first = state_file()["boot_id"]
        api("/api/stop", {})
        wait_phase(api, "ready", 40)
        assert state_file()["phase"] == "stopped"
        api("/api/install", {})
        wait_phase(api, "done", 60)
        assert state_file()["boot_id"] != first
        assert (root / "config.env").read_bytes() == original
        api("/api/stop", {})
        wait_phase(api, "ready", 40)
        print("cold start, authenticated console, chat, topology export, stop and restart verified")
    except Exception:
        for log in (root / "logs").glob("*.log"):
            content = log.read_text(encoding="utf-8", errors="replace")[-1800:]
            print(log.name, content.replace(PASSWORD, "[fixture]").replace(API_KEY, "[fixture]"), file=sys.stderr)
        raise
    finally:
        child.terminate()
        child.wait(timeout=15)
        child.stdout.close()
        if (folder / "startup.json").is_file():
            subprocess.run(command + ["--stop"], cwd=root, timeout=40, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--setup-zip", type=Path)
    source.add_argument("--exe", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="qingyi-startup-") as folder, ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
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
        try:
            run_wizard(root, python, server.server_port)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
