"""
Windows Launcher — 静默启动 bot + web console，单实例。

设计要点：
  1. 全程不开控制台窗口：子进程用 CREATE_NO_WINDOW，自己用 pythonw 启动。
     以前每个子进程都会弹一个 cmd 窗口，关掉窗口就等于杀掉进程组，
     所以"一关进程就掉"。
  2. 单实例：启动前用锁文件记 PID，发现旧实例还活着就直接退出，
     避免两个机器人连着同一个 NapCat 各回一遍消息。
  3. 日志写文件（追加），不再依赖控制台重定向。
     重定向是覆盖模式，一重启历史就没了，出问题根本没法追溯。
"""
import atexit
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

from bot.launcher_lock import acquire_lock, release_lock
from deploy.startup import data_path, read_env, stop_requested, write_state

# Windows: 子进程不创建控制台窗口
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def load_env(env_file):
    try:
        values = read_env(env_file)
    except FileNotFoundError:
        return False
    os.environ.update(values)
    return True


class Logger:
    """追加式日志。不写控制台（pythonw 下没有控制台）。"""

    def __init__(self, path):
        self.path = str(path)
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        except Exception:
            pass

    def __call__(self, msg=""):
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(str(msg) + "\n")
        except Exception:
            pass


def main():
    base_dir = Path(__file__).parent.resolve()
    # pythonw 下 sys.executable 可能指向 pythonw.exe，子进程用普通 python.exe 更稳
    py_exe = str(Path(sys.executable).parent / "python.exe")
    if not os.path.exists(py_exe):
        py_exe = sys.executable

    if not load_env(str(base_dir / "config.env")):
        return 1

    data_dir = data_path(base_dir, os.environ)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "share").mkdir(exist_ok=True)
    os.environ["DATA_DIR"] = str(data_dir)

    logs_dir = base_dir / "logs"
    logs_dir.mkdir(exist_ok=True)
    # 合并成一份主日志，便于排查
    log = Logger(str(data_dir / "bot_out.log"))
    log("")
    log("=" * 60)
    log("[启动] " + time.strftime("%Y-%m-%d %H:%M:%S") + "  launcher pid=" + str(os.getpid()))
    if not os.getenv("CEYLAN_ADMIN_HASH") and not os.getenv("WEB_ADMIN_PASSWORD", "").strip():
        log("[启动] 缺少管理员凭据，请先运行 setup.py 或在现有配置中设置 WEB_ADMIN_PASSWORD。")
        return 1

    # ── 单实例 ──
    try:
        ok, old = acquire_lock(data_dir)
    except OSError as exc:
        log(f"[启动] 单实例锁不可用 {type(exc).__name__}: {exc}")
        return 1
    if not ok:
        suffix = f" (pid={old})" if old else ""
        log(f"[启动] 另一个启动器持有锁{suffix}")
        return 0
    atexit.register(lambda: release_lock(data_dir))

    _web_secret = os.getenv("CEYLAN_SECRET_KEY") or os.getenv("WEB_SECRET_KEY", "").strip()
    if not _web_secret:
        _sec_file = data_dir / ".web_secret_key"
        try:
            if _sec_file.is_file():
                _web_secret = _sec_file.read_text(encoding="utf-8").strip()
            if not _web_secret:
                import secrets as _sec_mod
                _web_secret = _sec_mod.token_hex(32)
                _sec_file.write_text(_web_secret, encoding="utf-8")
                try:
                    os.chmod(_sec_file, 0o600)
                except OSError:
                    pass
        except OSError:
            import secrets as _sec_mod
            _web_secret = _sec_mod.token_hex(32)
    os.environ["CEYLAN_SECRET_KEY"] = _web_secret
    os.environ.setdefault("CEYLAN_ADMIN_USER", os.getenv("WEB_ADMIN_USER", "admin"))
    os.environ.setdefault("CEYLAN_DB_PATH", str(data_dir / "visitors.db"))
    os.environ["CEYLAN_BOT_STATUS_FILE"] = str(data_dir / "bot_status.json")
    os.environ["CEYLAN_CONTROL_DIR"] = str(data_dir / "control-v4")
    os.environ["CEYLAN_FUN_DIR"] = str(data_dir / "fun-v6")
    os.environ["CEYLAN_KEYS_DIR"] = str(data_dir / "keys-v5")
    os.environ["CEYLAN_CONTROL_DB"] = str(data_dir / "bot_control.db")
    os.environ["CEYLAN_FUN_DB"] = str(data_dir / "bot_fun.db")
    os.environ["CEYLAN_TELEMETRY_DB"] = str(data_dir / "bot_telemetry.db")
    os.environ["CEYLAN_OBSERVER_FILE"] = str(data_dir / "observer-status.json")
    if not os.getenv("CEYLAN_ADMIN_HASH", ""):
        _raw_pwd = os.getenv("WEB_ADMIN_PASSWORD", "").strip()
        try:
            from werkzeug.security import generate_password_hash
            os.environ["CEYLAN_ADMIN_HASH"] = generate_password_hash(_raw_pwd)
        except Exception:
            pass
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONUTF8", "1")

    children = []
    stopping = False
    boot_id = secrets.token_hex(16)
    os.environ["QINGYI_BOOT_ID"] = boot_id

    def publish(phase, reason=""):
        write_state(data_dir, {"boot_id": boot_id, "phase": phase, "reason": reason, "updated_at": time.time()})

    def spawn(name, script_dir, module):
        stream = (logs_dir / (name + ".log")).open("a", encoding="utf-8", errors="replace")
        command = [py_exe, "-X", "utf8", "-u"]
        if Path(py_exe).parent.resolve() == base_dir / "runtime":
            # The embeddable interpreter ignores the script folder in isolated mode.
            command.extend(["-c", "import os, runpy, sys; sys.path.insert(0, os.getcwd()); "
                            "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')"])
        command.append(module)
        try:
            child = subprocess.Popen(
                command,
                cwd=str(script_dir),
                env=os.environ.copy(),
                creationflags=CREATE_NO_WINDOW,
                stdout=stream, stderr=stream, stdin=subprocess.DEVNULL,
                close_fds=True,
            )
        except BaseException:
            stream.close()
            raise
        children.append((name, child, stream))
        log(f"[启动] {name} pid={child.pid} cwd={script_dir}")

    def request_shutdown(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)

    error = ""
    try:
        publish("starting")
        spawn("Bot", base_dir / "bot", "qq_openclaw_bridge.py")
        if stopping:
            return 0
        spawn("Web", base_dir / "website", "run_web.py")
        log("[启动] Bot 和 Web 已拉起")
        publish("running")
        while not stopping and not stop_requested(data_dir, boot_id):
            for name, child, _ in children:
                code = child.poll()
                if code is not None:
                    log(f"[启动器] {name} 提前退出 code={code}")
                    error = name.lower() + "_exited"
                    return code if code > 0 else 1
            time.sleep(0.4)
        return 0
    except OSError as exc:
        error = "startup_io"
        log(f"[启动器] 子进程启动失败 {type(exc).__name__}: {exc}")
        return 1
    finally:
        for name, child, _ in children:
            try:
                if child.poll() is None:
                    child.terminate()
            except OSError as exc:
                log(f"[停止] {name} 退出请求失败 {type(exc).__name__}")
        for name, child, stream in children:
            try:
                try:
                    child.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=6)
            except (OSError, subprocess.TimeoutExpired) as exc:
                log(f"[停止] {name} 等待退出失败 {type(exc).__name__}")
            finally:
                stream.close()
        try:
            publish("failed" if error else "stopped", error)
        except OSError:
            log("[停止] 无法保存启动状态")
        release_lock(data_dir)
        log("[停止] 已退出")


if __name__ == "__main__":
    sys.exit(main() or 0)
