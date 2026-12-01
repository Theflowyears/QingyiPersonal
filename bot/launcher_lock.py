"""Hold the launch lock for the lifetime of the process it protects."""
import errno
import os
from pathlib import Path
from threading import Lock

_held = {}
_guard = Lock()


def _pid_alive(pid):
    if pid <= 0:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid) and psutil.Process(pid).is_running()
    except Exception:
        pass
    if os.name == "nt":
        import csv
        import subprocess
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, creationflags=0x08000000,
        )
        return any(len(row) > 1 and row[1] == str(pid)
                   for row in csv.reader(result.stdout.splitlines()))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read_pid(path):
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def _lock_file(handle):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def acquire_lock(data_dir):
    root = Path(data_dir).resolve()
    pid_file = root / "launcher.lock"
    with _guard:
        if root in _held:
            return True, os.getpid()
        # The PID file remains readable by old launchers. The guard inode stays
        # in place across restarts so every contender locks the same object.
        handle = (root / ".launcher.guard").open("a+b")
        try:
            handle.seek(0)
            try:
                _lock_file(handle)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                return False, _read_pid(pid_file)
            old = _read_pid(pid_file)
            handle.seek(0)
            managed = handle.read(1) == b"1"
            if not managed and old != os.getpid() and _pid_alive(old):
                return False, old
            if not managed:
                handle.seek(0)
                handle.truncate(0)
                handle.write(b"1")
                handle.flush()
            pid_file.write_text(str(os.getpid()), encoding="utf-8")
            _held[root] = handle
            return True, old
        finally:
            if _held.get(root) is not handle:
                handle.close()


def release_lock(data_dir):
    root = Path(data_dir).resolve()
    with _guard:
        handle = _held.pop(root, None)
        if handle is None:
            return
        try:
            pid_file = root / "launcher.lock"
            if _read_pid(pid_file) == os.getpid():
                pid_file.unlink(missing_ok=True)
        finally:
            handle.close()
