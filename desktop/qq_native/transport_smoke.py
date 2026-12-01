"""Run private and group text through the actual accessibility driver on a synthetic window."""

import asyncio
from collections import deque
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from .driver import DesktopError
from .transport import DesktopSession, parse_config


async def _exercise(driver, pid, path):
    targets = (("private", "80002"), ("group", "80003"))
    config = parse_config({"version": 1, "pid": pid, "self_id": "80001", "allow_send": True,
                           "account": {"control": "Account", "equals": "80001"},
                           "conversations": [
                               {"kind": kind, "target_id": target, "history": "History", "author_history": "Authors",
                                "target": {"control": "Target", "equals": target}, "input": "Input", "send": "Send",
                                "actors": {"Self": "80001", "Peer": "80002"}}
                               for kind, target in targets]})
    session = DesktopSession(config, path, driver_factory=lambda: driver, interval=0.12)

    async def packet():
        return json.loads(await asyncio.wait_for(anext(session), 20))

    try:
        await session.start()
        for conversation in config.conversations:
            kind, target = conversation.kind, conversation.target_id
            if kind == "group":
                await session._background(driver.request, pid, "invoke", "Switch to fixture group")
            deadline = time.monotonic() + 15
            while conversation.journal_scope not in session.visible_scopes:
                if time.monotonic() >= deadline:
                    raise DesktopError("The native test conversation was not anchored.")
                await asyncio.sleep(0.15)
            await session._background(driver.request, pid, "invoke", "Inject peer message")
            incoming = await packet()
            if (incoming.get("message_type"), incoming.get("raw_message")) != (kind, "inbound " + target):
                raise DesktopError("The native test message did not match the active conversation.")
            session.acknowledge(incoming, True)
            target_key = "user_id" if kind == "private" else "group_id"
            request = json.dumps({"echo": "fixture-" + kind, "action": "send_" + kind + "_msg",
                                  "params": {target_key: int(target), "message": "reply to " + target}})
            await session.send(request)
            first = await packet()
            await session.send(request)
            repeated = await packet()
            history = await session._background(driver.request, pid, "read", "History")
            count = history.splitlines().count("Self: reply to " + target)
            if first.get("retcode") != 0 or repeated != first or count != 1:
                raise DesktopError(f"The native test readback failed ({kind}, count={count}, "
                                   f"first={first.get('retcode')}, repeated={repeated.get('retcode')}, "
                                   f"detail={first.get('wording')}).")
    finally:
        await session.close()
    return {"driver": driver.name, "fixture": True, "verified": True,
            "private": "inbound_and_local_receipt", "group": "inbound_and_local_receipt", "replay": "one_submission"}


def _verify_private_x_paste(driver, pid):
    text = "中文发送验收 🌏"
    with ExitStack() as refs:
        desktop = driver._own(refs, driver.desktop(0))
        nodes = deque(node for node in driver._children(refs, desktop)
                      if driver._call(driver.process, node) == pid)
        editors = []
        visited = 0
        while nodes and visited < driver.scan_limit:
            node = nodes.popleft()
            visited += 1
            if driver._call(driver.process, node) != pid:
                continue
            if driver._string(driver.control_name, node) == "Input":
                editors.append(node)
            nodes.extend(driver._children(refs, node))
        if nodes or len(editors) != 1:
            raise DesktopError("The private X paste test editor is not unique.")
        def guard():
            if driver.request(pid, "read", "Account") != "80001":
                raise DesktopError("The private X paste fixture account changed.")
        with patch.object(driver, "edit", return_value=None):
            driver.write_qq_editor(refs, editors[0], pid, text, guard)
    if (driver.request(pid, "read", "Input") != text
            or driver.request(pid, "read", "History") != "Peer: baseline"):
        raise DesktopError("The private X paste did not preserve text or submission boundaries.")
    driver.request(pid, "write", "Input", "")


def smoke(driver):
    command = ([str(driver.binary), "transport-fixture"] if sys.platform == "win32"
               else [sys.executable, "-B", "-m", "desktop.qq_native.linux_fixture", "--transport"])
    with subprocess.Popen(command) as process, tempfile.TemporaryDirectory(prefix="qq_native_transport_") as directory:
        try:
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    if driver.request(process.pid, "read", "Account") == "80001":
                        break
                except DesktopError:
                    time.sleep(0.15)
            else:
                raise DesktopError("The native transport test window did not expose its account control.")
            x_paste = sys.platform == "linux" and os.getenv("QQ_NATIVE_VERIFY_PASTE") == "1"
            if x_paste:
                _verify_private_x_paste(driver, process.pid)
            result = asyncio.run(_exercise(driver, process.pid, Path(directory) / "transport.db"))
            if x_paste:
                result["private_x11_utf8_paste_verified"] = True
            return result
        except TimeoutError as exc:
            raise DesktopError("The native transport test timed out.") from exc
        finally:
            if process.poll() is None:
                process.terminate()
