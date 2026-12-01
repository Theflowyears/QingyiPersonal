#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QingyiPersonal 一键部署引导（公开白板版）。

目标：新克隆的仓库，一条命令把"能打开面板"这件事备齐——
  1. 建 venv 并装依赖
  2. 生成 config.env（随机面板密钥 + 管理员凭据，API key 留空交给面板填）
  3. 可选：拉起 NapCat 容器（固定 MAC，设备指纹稳定；绝不重启已存在的容器）
  4. 打印面板地址 / 管理员凭据 / 下一步

设计边界（与 AGENTS.md 红线一致）：
  · 只在本仓库目录内动作；不碰任何远端生产机。
  · config.env 已存在时绝不覆盖（先备份原则），只提示。
  · NapCat 容器已存在时绝不 restart/recreate（QQ 登录态高于一切），只报告。
  · 本脚本只用标准库——它在 venv 建立之前就要能跑。

用法：
  python setup.py                 # 交互式：生成配置并提示启动
  python setup.py --napcat        # 顺带创建 NapCat 容器（需要 docker）
  python setup.py --start         # 生成后直接后台拉起 launcher
  python setup.py --non-interactive  # 全自动：随机管理员密码并打印一次
"""
import argparse
import hashlib
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from deploy.startup import atomic_text, data_path, local_ready, put_stop_request, read_env, read_state, wait_ready
from deploy.topology import load as load_topology

ROOT = Path(__file__).resolve().parent
IS_WIN = os.name == "nt"


def say(msg=""):
    print(msg, flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def py_in_venv():
    return str(ROOT / "venv" / ("Scripts/python.exe" if IS_WIN else "bin/python"))


def portable_runtime():
    return IS_WIN and Path(sys.executable).resolve() == (ROOT / "runtime" / "python.exe").resolve()


def ensure_python():
    if sys.version_info < (3, 10):
        raise SystemExit("需要 Python 3.10+，当前 %s" % platform.python_version())


def ensure_venv(skip, report=say):
    if skip:
        report("使用当前 Python 环境")
        interpreter = sys.executable
    else:
        interpreter = py_in_venv()
        if not Path(interpreter).is_file():
            report("创建独立 Python 环境")
            r = run([sys.executable, "-X", "utf8", "-m", "venv", str(ROOT / "venv")], timeout=180)
            if r.returncode != 0:
                raise SystemExit("venv 创建失败。请确认 Python 已启用 venv，且当前目录可写。")
        else:
            report("检查现有 Python 环境")
    requirements = ROOT / "requirements.txt"
    stamp = ROOT / "venv" / ".requirements-sha256"
    expected = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if not skip and stamp.is_file() and stamp.read_text(encoding="ascii").strip() == expected:
        probe = run([interpreter, "-X", "utf8", "-c", "import flask, httpx, websockets"], timeout=25)
        if probe.returncode == 0:
            report("复用已有运行环境")
            return
    report("正在安装项目 Python 依赖")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    r = run([interpreter, "-X", "utf8", "-m", "pip", "install", "--disable-pip-version-check",
             "--no-input", "--progress-bar", "off", "-r", str(requirements)], env=env, timeout=600)
    if r.returncode != 0:
        details = (r.stderr + "\n" + r.stdout).lower()
        diagnoses = (
            ("unicodeencodeerror", "Python 编码与安装路径不兼容。"),
            ("winerror 206", "路径过长，请移到更短的目录。"),
            ("permissionerror", "安装目录不可写或被其他进程占用。"),
            ("no matching distribution found", "本机 Python 版本或软件源缺少所需依赖，请使用 Python 3.14 或 Windows EXE。"),
            ("certificate verify failed", "软件源的 TLS 证书校验失败。"),
            ("failed building wheel", "软件源只提供源码或本机缺少构建工具，请使用 Windows EXE 或预编译 wheel。"),
            ("subprocess-exited-with-error", "依赖的构建进程退出。"),
        )
        clue = next((hint for pattern, hint in diagnoses if pattern in details), "检查 Python 环境和软件源是否可达。")
        raise SystemExit(f"依赖安装失败（退出码 {r.returncode}）。{clue}")
    if not skip:
        atomic_text(stamp, expected + "\n")
    report("Python 依赖已就绪")


def write_config(cfg, text):
    """Publish a complete initial config if no instance has created one yet."""
    fd, name = tempfile.mkstemp(prefix=".setup-", suffix=".tmp", dir=cfg.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        # Link after close so a concurrent launch sees the complete file.
        os.link(name, cfg)
    finally:
        Path(name).unlink(missing_ok=True)


def gen_config(args, *, overrides=None, report=say):
    """从 .env.example 生成 config.env；已存在则绝不覆盖。返回 (path, created, creds)。"""
    cfg = ROOT / "config.env"
    example = ROOT / ".env.example"
    if cfg.exists():
        report("找到现有 config.env，使用原配置")
        return cfg, False, None
    if not example.exists():
        raise SystemExit("缺少 .env.example，无法生成配置")
    text = example.read_text(encoding="utf-8")
    secret = secrets.token_hex(24)
    admin_user = args.admin_user or "admin"
    admin_pass = args.admin_password or secrets.token_urlsafe(18)
    if any(any(ord(ch) < 32 for ch in value) for value in (admin_user, admin_pass)):
        raise ValueError("管理员名称和密码不能包含换行或控制字符。")
    updates = {
        "WEB_SECRET_KEY": secret,
        "WEB_ADMIN_USER": admin_user,
        "WEB_ADMIN_PASSWORD": admin_pass,
        "WEB_HOST": "127.0.0.1",
        "WEB_PORT": str(args.port),
        "DATA_DIR": "./data",
        "ONEBOT_WS": "ws://127.0.0.1:3001",
        **(overrides or {}),
    }
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                lines.append("%s=%s" % (key, updates.pop(key)))
                continue
        lines.append(line)
    lines.extend("%s=%s" % item for item in updates.items())
    write_config(cfg, "\n".join(lines) + "\n")
    report("首次配置已保存到 config.env")
    return cfg, True, {"user": admin_user, "pass": admin_pass}


def ensure_data():
    cfg = ROOT / "config.env"
    folder = data_path(ROOT, read_env(cfg) if cfg.is_file() else {})
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "share").mkdir(exist_ok=True)
    (ROOT / "logs").mkdir(exist_ok=True)
    return folder


def napcat_mac():
    """固定 MAC：首次生成后落盘，之后复用——设备指纹稳定，QQ 不易风控。"""
    f = ensure_data() / "napcat_mac.txt"
    if f.exists():
        mac = f.read_text(encoding="utf-8").strip()
        if mac:
            return mac
    import random
    octets = [0x02] + [random.randint(0, 255) for _ in range(5)]
    mac = ":".join("%02x" % b for b in octets)
    f.write_text(mac, encoding="utf-8")
    return mac


def ensure_napcat():
    say("[3/4] NapCat（--napcat）")
    if not shutil.which("docker"):
        say("      未找到 docker，跳过。手动部署见 README「QQ 接入」。")
        return
    name = "napcat"
    exists = run(["docker", "ps", "-a", "--format", "{{.Names}}"])
    names = (exists.stdout or "").split()
    if name in names:
        state = run(["docker", "inspect", "-f", "{{.State.Running}}", name]).stdout.strip()
        say("      容器已存在（running=%s）——绝不重启/重建，保护 QQ 登录态。" % state)
        say("      如需扫码：打开面板「QQ 登录」，或 docker logs %s" % name)
        return
    mac = napcat_mac()
    say("      创建容器（固定 MAC %s）…" % mac)
    cmd = ["docker", "run", "-d", "--name", name, "--mac-address", mac,
           "-p", "127.0.0.1:3001:3001", "-p", "127.0.0.1:6099:6099",
           "-e", "NAPCAT_UID=1000", "-e", "NAPCAT_GID=1000",
           "--restart", "unless-stopped",
           "mlikiowa/napcat-docker:latest"]
    r = run(cmd)
    if r.returncode != 0:
        say("      创建失败：%s" % (r.stderr or r.stdout)[-300:])
        say("      可手动执行：%s" % " ".join(cmd))
    else:
        say("      已创建。首次登录需扫码：面板「QQ 登录」或 docker logs napcat")


def start_stack(report=say):
    report("启动机器人和 Web 控制台")
    py = py_in_venv() if not portable_runtime() and Path(py_in_venv()).is_file() else sys.executable
    with (ROOT / "logs" / "setup_start.log").open("a", encoding="utf-8") as stream:
        kw = {"stdout": stream, "stderr": stream, "stdin": subprocess.DEVNULL, "cwd": str(ROOT)}
        if IS_WIN:
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        else:
            kw["start_new_session"] = True
        return subprocess.Popen([py, "-X", "utf8", str(ROOT / "launcher.py")], **kw)


def stop_stack(folder, timeout=30):
    state = read_state(folder)
    if state.get("phase") not in {"starting", "running"}:
        return
    boot_id = state["boot_id"]
    put_stop_request(folder, boot_id)
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        current = read_state(folder)
        if current.get("boot_id") == boot_id and current.get("phase") in {"stopped", "failed"}:
            return
        if current.get("boot_id") != boot_id:
            raise ValueError("后台启动实例已变化，请重新查询状态。")
        time.sleep(0.35)
    raise ValueError("后台未确认停止。请查看 logs/，或用 systemctl 管理服务。")


def main():
    ap = argparse.ArgumentParser(description="QingyiPersonal 一键部署引导")
    ap.add_argument("--napcat", action="store_true", help="创建 NapCat 容器（固定 MAC，需 docker）")
    ap.add_argument("--no-venv", action="store_true", help="不建 venv，用当前解释器")
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--start", action="store_true", help="生成后后台启动")
    action.add_argument("--stop", action="store_true", help="正常停止当前目录的后台")
    action.add_argument("--status", action="store_true", help="检查当前目录的后台")
    ap.add_argument("--activate-standby", action="store_true", help="人工隔离旧主后，明确启动备用节点")
    ap.add_argument("--port", type=int, default=5000, help="面板端口（默认 5000）")
    ap.add_argument("--admin-user", default="", help="面板管理员用户名（默认 admin）")
    ap.add_argument("--admin-password", default="", help="面板管理员密码（默认随机生成）")
    ap.add_argument("--non-interactive", action="store_true", help="等价于默认随机密码，不提问")
    ap.add_argument("--mark-complete", action="store_true", help="直接标记初始化完成（生产式部署跳过向导，向导置惰性）")
    ap.add_argument("--gui", action="store_true", help="打开本机浏览器部署向导")
    ap.add_argument("--wizard-port", type=int, default=8765, help="浏览器部署向导的本机端口")
    ap.add_argument("--no-browser", action="store_true", help="只打印部署向导的地址")
    args = ap.parse_args()
    if not 1024 <= args.port <= 65535:
        ap.error("--port must be an integer between 1024 and 65535")

    ensure_python()
    config_file = ROOT / "config.env"
    config = read_env(config_file) if config_file.is_file() else {}
    folder = data_path(ROOT, config)
    if args.status or args.stop:
        if args.stop:
            try:
                stop_stack(folder)
            except ValueError as exc:
                raise SystemExit(str(exc)) from None
            say("后台已停止或没有待停止的实例")
        else:
            state = read_state(folder)
            port = int(config.get("WEB_PORT", "5000"))
            say("已验证本实例 Web 后台" if local_ready(folder, port) else "未就绪，上次记录：" + state.get("phase", "未启动"))
        return
    if args.gui:
        from deploy.visual_installer import run_wizard
        run_wizard(sys.modules[__name__], args)
        return

    say("=" * 56)
    say("QingyiPersonal 部署引导（公开白板版 · 不含任何预设人格）")
    say("=" * 56)
    plan, _ = load_topology(folder)
    if args.start and plan["role"] == "standby" and not args.activate_standby:
        raise SystemExit("当前是备节点。确认旧主已隔离后，使用 --start --activate-standby。")
    if not portable_runtime():
        ensure_venv(args.no_venv)
    cfg, created, creds = gen_config(args, overrides={"ONEBOT_ENABLED": "1" if args.napcat else "0",
                                                      "QQ_DRY_RUN": "0" if args.napcat else "1"})
    folder = ensure_data()
    if args.mark_complete:
        marker = folder / ".setup_complete"
        marker.write_text("marked by setup.py", encoding="utf-8")
        say("      已标记初始化完成：/setup 向导将惰性（生产式部署）")
    if args.napcat:
        ensure_napcat()
    else:
        say("[3/4] 跳过 NapCat（未加 --napcat）。QQ 接入见 README。")
    if args.start:
        port = int(read_env(cfg).get("WEB_PORT", args.port))
        if not local_ready(folder, port):
            try:
                wait_ready(folder, port, start_stack())
            except ValueError as exc:
                raise SystemExit(str(exc)) from None
        say("本实例 Web 就绪，模型与 QQ 状态可在后台查询。")
    else:
        say("[4/4] 未自动启动（加 --start 可后台拉起）")

    say("")
    say("─" * 56)
    say("下一步：")
    if not args.start:
        say("  1. 启动：  %s launcher.py" % (py_in_venv() if (ROOT/'venv').exists() else sys.executable))
    say("  2. 打开面板：http://127.0.0.1:%s/admin/login" % read_env(cfg).get("WEB_PORT", "5000"))
    if created and creds:
        say("  3. 管理员登录（仅此一次打印，请记好）：")
        say("       用户名：%s" % creds["user"])
        say("       密码：  %s" % creds["pass"])
    else:
        say("  3. 用 config.env 里的 WEB_ADMIN_USER / WEB_ADMIN_PASSWORD 登录")
    say("  4. 登录后进入「快速配置向导 /setup」：填 API → 扫码登录 QQ → 看后台状态")
    say("─" * 56)


if __name__ == "__main__":
    main()
