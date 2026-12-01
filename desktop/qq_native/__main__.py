"""Inspect a desktop process or run a scoped QQ workflow."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

from .driver import DesktopError, DesktopNotInvoked, open_driver
from .inbox import poll
from .workflow import load_plan, retire, run


def smoke(driver):
    fixture = ([str(driver.binary), "fixture"] if sys.platform == "win32"
               else [sys.executable, "-B", "-m", "desktop.qq_native.linux_fixture"])
    with subprocess.Popen(fixture) as process:
        try:
            end = time.monotonic() + 12
            while time.monotonic() < end:
                if process.poll() is not None:
                    raise DesktopError("The test window exited before becoming accessible.")
                info = driver.request(process.pid, "probe")
                if info["complete"] and info["controls"] >= 10:
                    break
                time.sleep(0.2)
            else:
                raise DesktopError("The test window did not expose its controls.")

            try:
                driver.request(process.pid, "write", "Ambiguous", "must never be written")
            except DesktopError as exc:
                if "ambiguous" not in str(exc):
                    raise
            else:
                raise DesktopError("The driver allowed an ambiguous target.")

            value = "native smoke Ω 测试"
            common = {"version": 1, "account": {"control": "Account", "equals": "test-account"},
                      "target": {"control": "Target", "equals": "test-target"}}
            signature = dict(common, feature="profile.signature", operation_id="native-signature",
                             fields={"Input": value}, submit="Apply", receipt="Result", expected=value)
            message = dict(common, feature="chat.private", operation_id="native-message",
                           fields={"Input": value}, submit="Send", receipt="History", expected=value)
            read_history = dict(common, feature="chat.read", receipt="History")
            with tempfile.TemporaryDirectory(prefix="qq_native_receipts_") as folder:
                state = Path(folder) / "journal.sqlite3"
                before = poll(driver, process.pid, read_history)["cursor"]
                rejected = dict(signature, operation_id="native-rejected", submit="Missing submit")
                if run(driver, process.pid, rejected, apply=True, state=state).get("reason") != "submit_preflight_rejected":
                    raise DesktopError("The driver did not distinguish rejection before submission.")
                for plan in (signature, message):
                    first = run(driver, process.pid, plan, apply=True, state=state)
                    again = run(driver, process.pid, plan, apply=True, state=state)
                    if (first["status"] != "verified" or not first["submit_attempted"]
                            or again["status"] != "verified" or again["submit_attempted"]):
                        raise DesktopError("A native workflow did not verify its effect and replay.")
                if run(driver, process.pid, read_history)["value"].splitlines() != ["previous event", value]:
                    raise DesktopError("Expected exactly one visible history entry.")
                arrived = poll(driver, process.pid, read_history, before)
                if ([event["text"] for event in arrived["events"]] != [value]
                        or arrived != poll(driver, process.pid, read_history, before)
                        or poll(driver, process.pid, read_history, arrived["cursor"])["events"]):
                    raise DesktopError("The read cursor lost or duplicated a visible history entry.")
                complete_lines = dict(read_history, line_mode="terminated")
                checkpoint = poll(driver, process.pid, complete_lines)["cursor"]
                if poll(driver, process.pid, complete_lines, checkpoint)["status"] != "awaiting_line":
                    raise DesktopError("The partial history line was not retained.")
                try:
                    driver.request(process.pid, "invoke", "Finish history line", guards={"Target": "wrong"})
                except DesktopNotInvoked:
                    pass
                else:
                    raise DesktopError("The native guard allowed a mismatched target.")
                driver.request(process.pid, "invoke", "Finish history line")
                for _ in range(10):
                    completed = poll(driver, process.pid, complete_lines, checkpoint)
                    if completed["status"] == "observed":
                        break
                    time.sleep(0.1)
                if [event["text"] for event in completed["events"]] != [value]:
                    raise DesktopError("The completed native history line was not recovered exactly once.")
                wrong = dict(signature, operation_id="native-wrong-target",
                             target={"control": "Target", "equals": "unrelated-target"})
                try:
                    run(driver, process.pid, wrong, apply=True, state=state)
                except DesktopError as exc:
                    if "target could not be verified" not in str(exc):
                        raise
                else:
                    raise DesktopError("A mismatched target was accepted.")
            if driver.request(process.pid, "read", "Apply count") != "1":
                raise DesktopError("The expected change was not applied exactly once.")
            return {**info, "driver": driver.name, "fixture": True, "verified": True,
                    "ambiguous_target_blocked": True, "mismatched_target_blocked": True,
                    "submit_preflight_rejection_verified": True, "complete_line_poll_verified": True,
                    "workflows": ["profile.signature", "chat.private", "chat.read", "history.poll"],
                    "apply_count": 1}
        finally:
            if process.poll() is None:
                process.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("probe", help="Show control-type counts, without text or actions.")
    probe.add_argument("--pid", type=int, required=True)
    probe.add_argument("--raw", action="store_true", help="Inspect the raw Windows accessibility view.")
    catalog = commands.add_parser("catalog", help="Save accessible control labels to a private local file.")
    catalog.add_argument("--pid", type=int, required=True)
    catalog.add_argument("--out", type=Path, required=True)
    catalog.add_argument("--raw", action="store_true", help="Inspect the raw Windows accessibility view.")
    workflow = commands.add_parser("run", help="Check or apply a scoped version 1 workflow.")
    workflow.add_argument("--pid", type=int, required=True)
    workflow.add_argument("--plan", type=Path, required=True)
    workflow.add_argument("--state", type=Path)
    workflow.add_argument("--apply", action="store_true")
    release = commands.add_parser("retire", help="Release a pending scope and retain its uncertain result.")
    release.add_argument("--plan", type=Path, required=True)
    release.add_argument("--state", type=Path, required=True)
    watch = commands.add_parser("poll", help="Read visible additions from an optional cursor.")
    watch.add_argument("--pid", type=int, required=True)
    watch.add_argument("--plan", type=Path, required=True)
    watch.add_argument("--cursor")
    check = commands.add_parser("check-config", help="Validate adapter configuration without opening QQ.")
    check.add_argument("--config", type=Path, required=True)
    commands.add_parser("smoke", help="Exercise only the built-in test window.")
    commands.add_parser("transport-smoke", help="Verify private and group transport against the test window.")
    space_test = commands.add_parser("space-smoke", help="Verify private space operations on the Linux test window.")
    space_test.add_argument("--rounds", type=int, choices=range(1, 65), default=12, metavar="1–64")
    options = parser.parse_args()
    if hasattr(options, "pid") and options.pid <= 0:
        parser.error("--pid must be a positive process ID")
    if getattr(options, "raw", False) and sys.platform != "win32":
        parser.error("--raw is a Windows UI Automation option.")
    if options.command == "space-smoke" and sys.platform != "linux":
        parser.error("The space smoke fixture requires Linux AT-SPI and GTK 3.")
    try:
        if options.command == "check-config":
            from .transport import load_config

            config = load_config(options.config)
            print(json.dumps({"valid": True, "scopes": len(config.conversations),
                              "workflows": len(config.workflows), "sending_enabled": config.allow_send},
                             sort_keys=True))
            return 0
        if options.command == "retire":
            print(json.dumps(retire(load_plan(options.plan, legacy_retirement=True), options.state), sort_keys=True))
            return 0
        driver = open_driver()
        if options.command in {"probe", "catalog"}:
            operation = "raw-" + options.command if options.raw else options.command
            result = driver.request(options.pid, operation)
            names = result.pop("catalog", None)
            if options.command == "catalog":
                handle = os.open(options.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(handle, "w", encoding="utf-8") as file:
                    json.dump({"probe": result, "controls": names}, file, ensure_ascii=False, indent=2)
            print(json.dumps({**result, "driver": driver.name}, sort_keys=True))
            return 0 if result["roots"] else 1
        if options.command == "run":
            result = run(driver, options.pid, load_plan(options.plan), apply=options.apply, state=options.state)
            print(json.dumps(result, sort_keys=True))
            return 2 if result["status"] in {"unknown", "not_submitted"} else 0
        if options.command == "poll":
            result = poll(driver, options.pid, load_plan(options.plan), options.cursor)
            print(json.dumps(result, sort_keys=True))
            return 2 if result["status"] == "gap" else 0
        if options.command == "transport-smoke":
            from .transport_smoke import smoke as transport_smoke
            result = transport_smoke(driver)
        elif options.command == "space-smoke":
            from .space_smoke import smoke as space_smoke
            result = space_smoke(driver, options.rounds)
        else:
            result = smoke(driver)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (DesktopError, OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
