"""Exercise privacy and durable readback against a synthetic native desktop."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .driver import DesktopError, open_driver
from .transport import DesktopSession, parse_config
from .workflow import run


def smoke(driver, rounds=12):
    command = [sys.executable, "-B", "-m", "desktop.qq_native.linux_fixture", "--space"]
    with subprocess.Popen(command) as process, tempfile.TemporaryDirectory(prefix="qq_space_smoke_") as folder:
        try:
            until = time.monotonic() + 12
            while time.monotonic() < until and process.poll() is None:
                try:
                    if driver.request(process.pid, "read", "Account") == "80001":
                        break
                except DesktopError:
                    pass
                time.sleep(0.15)
            else:
                raise DesktopError("The space fixture did not expose its account control.")
            return _exercise(driver, process.pid, Path(folder) / "space.sqlite3", rounds)
        finally:
            if process.poll() is None:
                process.terminate()


def _exercise(driver, pid, state, rounds):
    private = "仅自己可见"

    def document(key, text, edit=False):
        plan = {
            "version": 1, "feature": "space.edit" if edit else "space.publish", "operation_id": key,
            "account": {"control": "Account", "equals": "80001"},
            "target": {"control": "Target", "equals": "fixture-post-1" if edit else "80001"},
            "audience": {"control": "Audience", "equals": private}, "fields": {"Input": text},
            "submit": "Apply" if edit else "Send", "receipt": "Result" if edit else "History",
            "expected": private + "\t" + text,
        }
        if edit:
            plan["owner"] = {"control": "Owner", "equals": "80001"}
        else:
            plan["receipt_order"] = "newest_first"
        return plan

    def apply(plan, provider=driver):
        return run(provider, pid, plan, apply=True, state=state)

    baseline = driver.request(pid, "read", "History")
    driver.request(pid, "invoke", "Select fixture public audience")
    first = document("public-denied", "公开选项必须拦截")
    if apply(first).get("reason") != "preparation_unverified":
        raise DesktopError("A public audience passed the private workflow.")
    if driver.request(pid, "read", "Input") or driver.request(pid, "read", "History") != baseline:
        raise DesktopError("Rejecting a public draft caused an effect.")
    driver.request(pid, "invoke", "Select fixture self-only audience")
    other = document("separate-window", "另一个窗口的凭据不可用")
    other["account"]["control"] = "Foreign account"
    try:
        apply(other)
    except DesktopError as exc:
        if "different window" not in str(exc):
            raise
    else:
        raise DesktopError("A different window supplied an account credential.")

    for index in range(rounds):
        plan = document(f"soak-{index}", f"隔离空间验收 {index} 🌏")
        submitted, replayed = apply(plan), apply(plan)
        if (submitted.get("evidence") != "receipt_observed" or not submitted.get("submit_attempted")
                or not replayed.get("replay") or replayed.get("submit_attempted")):
            raise DesktopError(f"Space submission or replay did not verify at iteration {index}.")

    registered = document("registered-private", "通过原生通道发布隔离测试动态")
    registered["audience"]["pick"] = "可见范围"
    driver.request(pid, "invoke", "Select fixture public audience")
    asyncio.run(_check_registered_action(driver, pid, state, registered))
    if driver.request(pid, "read", "Audience") != private:
        raise DesktopError("The registered workflow did not select the self-only audience.")

    class LostAcknowledgement:
        def request(self, pid, operation, selector, value="", *, guards):
            result = driver.request(pid, operation, selector, value, guards=guards)
            if operation == "invoke":
                raise DesktopError("Synthetic loss of the invocation acknowledgement.")
            return result

    delayed = document("lost-ack", "确认丢失后核对同一条动态")
    unknown = apply(delayed, LostAcknowledgement())
    reconciled = apply(delayed, open_driver())
    history = driver.request(pid, "read", "History").splitlines()
    if (unknown["status"] != "unknown" or reconciled.get("evidence") != "receipt_observed"
            or reconciled.get("submit_attempted") or history.count(delayed["expected"]) != 1
            or len(history) != rounds + 3 or history.count(registered["expected"]) != 1):
        raise DesktopError("An uncertain private post was lost or duplicated.")

    driver.request(pid, "invoke", "Open fixture owned post")
    edited = apply(document("edit-own", "修改自己的私密动态", edit=True))
    if edited.get("evidence") != "receipt_observed" or not edited.get("submit_attempted"):
        raise DesktopError("The owned private edit did not have readback evidence.")
    return {"fixture": True, "verified": True, "rounds": rounds, "public_blocked": True,
            "cross_window_blocked": True, "reconciled_without_reposting": True, "private_edit": True,
            "registered_transport_verified": True, "private_picker_verified": True}


async def _check_registered_action(driver, pid, state, plan):
    key = plan["operation_id"]
    config = parse_config({"version": 1, "pid": pid, "self_id": "80001", "account": plan["account"],
                           "workflows": {key: plan}})
    session = DesktopSession(config, state, driver_factory=lambda: driver)

    async def request(echo, params):
        await session.send(json.dumps({"echo": echo, "action": "run_native_workflow", "params": params}))
        response = json.loads(await asyncio.wait_for(anext(session), 12))
        if response.get("echo") != echo:
            raise DesktopError("The auxiliary workflow response did not match its request.")
        return response

    try:
        await session.start()
        changed = await request("reject", {"id": key, "target": "80002"})
        first = await request("apply", {"id": key})
        old = await request("replay", {"id": key})
        if (changed["retcode"] != 1400 or first["retcode"] != 0 or not first["data"]["submit_attempted"]
                or old["retcode"] != 0 or not old["data"]["replay"] or old["data"]["submit_attempted"]):
            raise DesktopError("The auxiliary workflow did not enforce its registered intent.")
    finally:
        await session.close()
