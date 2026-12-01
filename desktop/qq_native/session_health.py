"""Read-only uptime observation for an isolated Linux QQ desktop."""

import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

from .driver import DesktopError, open_driver


_SIGNED_IN = {("消息", "toggle button"), ("联系人", "toggle button"), ("空间", "push button")}
_LOGIN = {("二维码", "image"), ("账密登录", "static")}
_LOGIN_SHORTCUT = {("其他登录方式", "push button"), ("登录", "push button")}
_OFFLINE = {"重新登录", "重新连接", "账号已下线", "网络连接异常"}
_OBSERVED_NAMES = {name for name, _ in _SIGNED_IN | _LOGIN | _LOGIN_SHORTCUT} | _OFFLINE
_INTERRUPTED = {"not_running", "login_required", "offline_notice"}


def classify_view(catalog):
    controls = {(item.get("name"), item.get("role")) for item in catalog.get("catalog", [])}
    if _LOGIN <= controls or _LOGIN_SHORTCUT <= controls:
        return "login_required"
    if any(name in _OFFLINE and role in {"alert", "dialog", "push button"} for name, role in controls):
        return "offline_notice"
    if catalog.get("complete") and _SIGNED_IN <= controls:
        return "signed_in_surface"
    return "unverified_surface"


def update(previous, phase, process, *, epoch, wall, mono, max_gap):
    """Count only consecutive observable samples from the same QQ process."""
    same_boot = previous.get("epoch") == epoch
    old = previous.get("phase")
    delta = mono - previous.get("checked_mono", mono)
    adjacent = same_boot and 0 <= delta <= max_gap
    signed = phase == "signed_in_surface"
    continued = (signed and adjacent and old == phase and process == previous.get("process"))
    streak_start = previous["streak_start_mono"] if continued else mono
    signed_streak = round(mono - streak_start, 1) if signed else 0
    last_known = previous.get("last_known_phase")
    confirmed_break = phase in _INTERRUPTED and last_known == "signed_in_surface"
    recovered = signed and last_known in _INTERRUPTED
    process_key = previous.get("last_process")
    replaced = bool(same_boot and process and process_key and process != process_key)
    return {
        "version": 1, "epoch": epoch, "phase": phase, "process": process,
        "checked_at": wall, "checked_mono": mono,
        "streak_start_mono": streak_start if signed else None,
        "signed_in_since": (previous["signed_in_since"] if continued else wall) if signed else None,
        "signed_in_streak_s": signed_streak,
        "longest_observed_s": max(previous.get("longest_observed_s", 0), signed_streak),
        "last_signed_in_at": wall if signed else previous.get("last_signed_in_at"),
        "last_known_phase": phase if signed or phase in _INTERRUPTED else last_known,
        "last_process": process or (process_key if same_boot else None),
        "samples": previous.get("samples", 0) + 1,
        "unknown_samples": previous.get("unknown_samples", 0) + int(not signed and phase not in _INTERRUPTED),
        "sampling_gaps": previous.get("sampling_gaps", 0) + int(bool(previous) and not adjacent),
        "confirmed_interruptions": previous.get("confirmed_interruptions", 0) + int(confirmed_break),
        "last_interruption_at": wall if confirmed_break else previous.get("last_interruption_at"),
        "last_interruption_reason": phase if confirmed_break else previous.get("last_interruption_reason"),
        "confirmed_recoveries": previous.get("confirmed_recoveries", 0) + int(recovered),
        "last_recovery_at": wall if recovered else previous.get("last_recovery_at"),
        "process_changes": previous.get("process_changes", 0) + int(replaced),
    }


def _read_own_bus(path, uid):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != uid or meta.st_mode & 0o077:
            raise ValueError("The desktop bus file is not private to its session user.")
        value = stream.read(1025).decode("ascii").strip()
    if not re.fullmatch(r"unix:(?:path|abstract)=[^\s;,]+(?:,guid=[0-9a-f]+)?", value):
        raise ValueError("The desktop bus address is unavailable.")
    return value


def _main_qq_process(binary, uid):
    matches = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != uid or os.readlink(entry / "exe") != str(binary):
                continue
            with (entry / "cmdline").open("rb") as stream:
                args = stream.read(16385)
            if len(args) > 16384 or not args.endswith(b"\0"):
                continue
            if any(arg.startswith(b"--type=") or arg == b"--type" for arg in args.split(b"\0")[1:]):
                continue
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            matches.append((int(entry.name), f"{entry.name}:{fields[19]}"))
        except (OSError, IndexError):
            continue
    return matches[0] if len(matches) == 1 else (None, None)


def sample(unit, executable, profile, user, display):
    import pwd

    process_key = None
    try:
        info = subprocess.check_output(["systemctl", "show", unit, "-p", "ActiveState", "-p", "MainPID"],
                                       text=True, stderr=subprocess.DEVNULL, timeout=4)
        state = dict(line.split("=", 1) for line in info.splitlines() if "=" in line)
        if state.get("ActiveState") in {"failed", "inactive"}:
            return "not_running", None
        if state.get("ActiveState") != "active" or int(state.get("MainPID", 0)) <= 1:
            return "starting_or_stopping", None
        uid = pwd.getpwnam(user).pw_uid
        if not uid:
            raise ValueError("The QQ renderer cannot share the root identity.")
        pid, process_key = _main_qq_process(executable.resolve(strict=True), uid)
        if pid is None:
            return "process_unverified", None
        run = profile / "run"
        code = Path(__file__).resolve().parents[2]
        runtime = executable.parents[3] / "runtime" / "usr" / "lib" / (os.uname().machine + "-linux-gnu")
        address = _read_own_bus(run / "desktop-dbus", uid)
        child = subprocess.run([
            "nsenter", "--target", state["MainPID"], "--mount", "--", "runuser", "-u", user, "--", "env",
            "DISPLAY=:" + str(display), "XAUTHORITY=" + str(run / "Xauthority"), "XDG_RUNTIME_DIR=" + str(run),
            "DBUS_SESSION_BUS_ADDRESS=" + address, "LD_LIBRARY_PATH=" + str(runtime), "NO_AT_BRIDGE=0",
            "PYTHONPATH=" + str(code), sys.executable, "-B", "-m", "desktop.qq_native.session_health",
            "--probe-pid", str(pid),
        ], capture_output=True, text=True, timeout=10, check=True)
        phase = child.stdout.strip()
        if phase not in {"signed_in_surface", "login_required", "offline_notice", "unverified_surface"}:
            raise ValueError("Unexpected QQ UI observation.")
        if _main_qq_process(executable.resolve(strict=True), uid) != (pid, process_key):
            return "process_unverified", None
        return phase, process_key
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        return "observation_unavailable", process_key


def _save(path, state):
    fd, temporary = tempfile.mkstemp(prefix=".session-health-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(state, sort_keys=True) + "\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-pid", type=int)
    parser.add_argument("--unit")
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--user")
    parser.add_argument("--display", type=int)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    if args.probe_pid is not None:
        try:
            print(classify_view(open_driver().status_controls(args.probe_pid, _OBSERVED_NAMES)))
        except DesktopError:
            return 2
        return 0
    if not (args.unit and args.executable and args.profile and args.user and args.state
            and args.display is not None and 0 <= args.display < 10000 and 10 <= args.interval <= 300):
        parser.error("Provide the desktop unit, executable, profile, user, display and private state path.")
    mode = args.state.parent.lstat()
    if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.geteuid() or mode.st_mode & 0o077:
        parser.error("The state parent must be owned by the monitor user and private.")
    epoch = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    try:
        with os.fdopen(os.open(args.state, os.O_RDONLY | os.O_NOFOLLOW), "r", encoding="utf-8") as stream:
            old = json.load(stream)
        if not isinstance(old, dict) or old.get("version") != 1:
            old = {}
    except (FileNotFoundError, json.JSONDecodeError):
        old = {}
    while True:
        phase, process = sample(args.unit, args.executable, args.profile, args.user, args.display)
        state = update(old, phase, process, epoch=epoch, wall=time.time(), mono=time.monotonic(),
                       max_gap=args.interval + 12)
        _save(args.state, state)
        if args.once or phase != old.get("phase") or process != old.get("process"):
            print(json.dumps(state, sort_keys=True), flush=True)
        if args.once:
            return 0
        old = state
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
