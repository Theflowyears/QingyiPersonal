"""One Windows/Linux acceptance entry point for the original QQ desktop module."""

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import unittest

from desktop.qq_native.driver import DesktopError, open_driver
from desktop.qq_native.workflow import READ_FEATURES, load_plan, run


ROOT = Path(__file__).resolve().parent


def _live_passed(result):
    if result["feature"] in READ_FEATURES:
        return result["status"] == "observed"
    return (result["status"] == "verified" and result.get("evidence") == "receipt_observed"
            and result["submit_attempted"] and not result["replay"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linux-lab", action="store_true",
                        help="Stage Ubuntu desktop components in a temporary test namespace.")
    parser.add_argument("--space-rounds", type=int, default=12, metavar="1–64",
                        help="Number of repeated private publish checks in the isolated Linux fixture.")
    parser.add_argument("--official-qq", action="store_true",
                        help="Include a fresh official Linux QQ login-page probe in --linux-lab.")
    parser.add_argument("--official-package", type=Path, help="Use an existing official DEB.")
    parser.add_argument("--official-sha256", help="Expected SHA-256 of the existing official DEB.")
    parser.add_argument("--live-pid", type=int, help="Also examine the already-open native client.")
    parser.add_argument("--plan", type=Path, action="append", default=[],
                        help="Run a scoped plan against --live-pid. May be repeated.")
    parser.add_argument("--apply", action="store_true", help="Explicitly apply supplied mutation plans.")
    parser.add_argument("--state", type=Path, help="Durable journal for explicitly applied plans.")
    parser.add_argument("--require-live", action="store_true",
                        help="Require live reads or fresh native submission receipts for all plans.")
    parser.add_argument("--replay-trace", type=Path, help="Verify a content-free capture using synthetic events.")
    options = parser.parse_args(argv)
    if not 1 <= options.space_rounds <= 64:
        parser.error("--space-rounds must be between 1 and 64.")
    if options.replay_trace:
        if any((options.linux_lab, options.official_qq, options.official_package, options.official_sha256,
                options.live_pid, options.plan, options.apply, options.state, options.require_live)):
            parser.error("--replay-trace is an isolated replay mode.")
        from bot.onebot_trace import replay
        from bot.onebot_transport import message_segments
        try:
            print(json.dumps(replay(options.replay_trace, message_segments), sort_keys=True))
            return 0
        except (OSError, ValueError) as exc:
            print("Trace replay failed: " + str(exc), file=sys.stderr)
            return 1
    if options.official_package or options.official_sha256:
        if (not options.official_qq or not options.official_package
                or not re.fullmatch(r"[a-fA-F0-9]{64}", options.official_sha256 or "")):
            parser.error("--official-package requires --official-qq and --official-sha256.")
    if options.official_qq and not options.linux_lab:
        parser.error("--official-qq requires --linux-lab.")
    if options.linux_lab:
        if sys.platform != "linux" or any((options.live_pid, options.plan, options.apply,
                                           options.state, options.require_live)):
            parser.error("--linux-lab is available for isolated Linux acceptance only.")
        return subprocess.call(
            ["/bin/sh", str(ROOT / "desktop/qq_native/linux_lab.sh"), sys.executable,
             str(ROOT), "official" if options.official_qq else "fixture",
             str(options.official_package.resolve()) if options.official_package else "",
             (options.official_sha256 or "").lower()],
            cwd=ROOT,
            env={**os.environ, "QQ_NATIVE_SPACE_ROUNDS": str(options.space_rounds)},
        )
    if (options.live_pid is not None and options.live_pid <= 0) or (options.plan and not options.live_pid):
        parser.error("Live plans require a positive --live-pid.")
    if options.apply and (not options.plan or not options.state):
        parser.error("--apply requires --plan and --state.")
    if options.require_live and not options.plan:
        parser.error("--require-live requires at least one --plan.")
    try:
        plans = [load_plan(path) for path in options.plan]
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    identifiers = [plan["operation_id"] for plan in plans if plan["feature"] not in READ_FEATURES]
    if len(set(identifiers)) != len(identifiers):
        parser.error("Live mutation plans require distinct operation IDs.")

    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_qq_native*.py")
    unit = unittest.TextTestRunner(verbosity=1).run(suite)
    if not unit.wasSuccessful() or unit.testsRun == 0:
        return 1
    report = {"unit": {"passed": unit.testsRun}, "native": {"status": "failed"},
              "live": {"status": "not_run", "plans": []}}
    try:
        process = subprocess.run(
            [sys.executable, "-B", "-m", "desktop.qq_native", "smoke"],
            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=90, check=False,
        )
        if process.returncode:
            raise DesktopError(process.stderr.strip() or "Native window test failed.")
        native = json.loads(process.stdout)
        if not native.get("verified"):
            raise DesktopError("Native window test did not verify read-back.")
        report["native"] = {"status": "verified", **native}
        process = subprocess.run(
            [sys.executable, "-B", "-m", "desktop.qq_native", "transport-smoke"],
            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=90, check=False,
        )
        if process.returncode:
            raise DesktopError(process.stderr.strip() or "Native transport test failed.")
        transport = json.loads(process.stdout.splitlines()[-1])
        if not transport.get("verified"):
            raise DesktopError("Native transport did not verify private and group replies.")
        report["transport"] = transport
        if sys.platform == "linux":
            process = subprocess.run(
                [sys.executable, "-B", "-m", "desktop.qq_native", "space-smoke", "--rounds",
                 str(options.space_rounds)],
                cwd=ROOT, capture_output=True, encoding="utf-8", timeout=90, check=False,
            )
            if process.returncode:
                raise DesktopError(process.stderr.strip() or "Native private space verification failed.")
            report["space"] = json.loads(process.stdout.splitlines()[-1])
            if not report["space"].get("verified"):
                raise DesktopError("Native private space did not verify publish, edit and replay.")
    except (DesktopError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        report["native"]["error"] = str(exc)
        print(json.dumps(report, sort_keys=True))
        return 1

    if options.live_pid:
        report["live"]["status"] = "probe_only"
        try:
            driver = open_driver()
            probe = driver.request(options.live_pid, "probe")
            probe.pop("catalog", None)
            report["live"]["probe"] = probe
            if not probe["roots"]:
                raise DesktopError("The live desktop tree is unavailable.")
            for plan in plans:
                result = run(driver, options.live_pid, plan, apply=options.apply, state=options.state)
                result.pop("value", None)
                report["live"]["plans"].append(result)
            if plans:
                report["live"]["status"] = ("verified" if all(map(_live_passed, report["live"]["plans"]))
                                            else "review_required")
        except (DesktopError, OSError, ValueError, sqlite3.Error) as exc:
            report["live"].update(status="blocked", error=str(exc))
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    if report["live"]["status"] == "blocked":
        return 2
    if options.require_live and report["live"]["status"] != "verified":
        return 2
    if any(result["status"] in {"unknown", "not_submitted"} for result in report["live"]["plans"]):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
