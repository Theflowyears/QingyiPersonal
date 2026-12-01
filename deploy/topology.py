"""Validate deployment plans and export inert Linux units for an operator to install."""

from io import BytesIO
import json
import re
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from .startup import atomic_text


MODES = {
    "local": ("本机运行", ("primary",)),
    "single": ("单台云服务器", ("primary",)),
    "pair": ("双机手动热备", ("primary", "standby")),
    "quorum": ("三节点仲裁演练", ("primary", "standby")),
}
ROLE_LABELS = {"primary": "主节点", "standby": "备节点"}
EXAMPLE_APP = "/opt/qqbot"
EXAMPLE_HA = "/opt/qingyi-ha"
HOST = re.compile(r"(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
PATH = re.compile(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+")


def service_user(value):
    if not isinstance(value, str) or value == "root" or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", value):
        raise ValueError("服务用户须为现有的非 root Linux 用户。")
    return value


def endpoint(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == "https" and parsed.hostname and HOST.fullmatch(parsed.hostname)
                and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
                and (parsed.port is None or parsed.port > 0)
                and re.fullmatch(r"/[A-Za-z0-9._/-]+", parsed.path)):
            return value
    except ValueError:
        pass
    raise ValueError("主节点探活地址须为不含凭据和参数的 HTTPS 路径。")


def validate(raw):
    if not isinstance(raw, dict):
        raise ValueError("部署配置格式错误。")
    fields = {"mode", "role", "app_dir", "service_user", "primary_probe", "arbiter_host", "arbiter_user"}
    if set(raw) - fields:
        raise ValueError("部署表单只能包含拓扑、目录和节点字段。")
    if any(not isinstance(value, str) or len(value) > 256 or any(ord(ch) < 32 for ch in value)
           for value in raw.values()):
        raise ValueError("部署字段格式错误。")
    mode = raw.get("mode", "local")
    role = raw.get("role", "primary")
    if mode not in MODES or role not in MODES[mode][1]:
        raise ValueError("节点角色与部署模式不匹配。")
    plan = {"mode": mode, "role": role}
    if mode != "local":
        app = raw.get("app_dir") or EXAMPLE_APP
        if not PATH.fullmatch(app) or set(app.split("/")) & {".", ".."}:
            raise ValueError("安装目录须为无空格的 Linux 绝对路径。")
        plan.update(app_dir=app, service_user=service_user(raw.get("service_user") or "qingyi"))
    if mode == "quorum":
        host = raw.get("arbiter_host") or "arbiter.example.com"
        if not HOST.fullmatch(host):
            raise ValueError("仲裁节点填写域名或 IPv4 地址。")
        plan.update(arbiter_host=host, arbiter_user=service_user(raw.get("arbiter_user") or "qingyi-ha"),
                    primary_probe=endpoint(raw.get("primary_probe") or "https://primary.example.com/admin/login"))
    return plan


def save(folder, plan):
    atomic_text(folder / "deployment.json", json.dumps(validate(plan), ensure_ascii=False) + "\n")


def load(folder):
    try:
        with (folder / "deployment.json").open("rb") as source:
            return validate(json.loads(source.read(8192))), True
    except (OSError, ValueError):
        return validate({}), False


def unit(plan):
    app = plan["app_dir"]
    install = "\n[Install]\nWantedBy=multi-user.target\n" if plan["role"] == "primary" else ""
    return f"""[Unit]
Description=QingyiPersonal
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=120
StartLimitBurst=4

[Service]
Type=simple
User={plan['service_user']}
WorkingDirectory={app}
ExecStart={app}/venv/bin/python -X utf8 {app}/launcher.py
Restart=on-failure
RestartSec=5s
TimeoutStopSec=35s
KillMode=mixed
UMask=0077
NoNewPrivileges=true
{install}"""


def quorum_files(plan):
    env = (
        "HA_PREVIEW_ONLY=1\nHA_SSH_STRICT=1\nAUTO_FAILOVER=0\nARBITER_BIND=127.0.0.1\nARBITER_PORT=18443\n"
        f"AU_HOST={plan['arbiter_host']}\nAU_SSH_USER={plan['arbiter_user']}\n"
        f"HK_PROBE_URL={plan['primary_probe']}\n"
        "SIGNAL_SSH_KEY=/opt/qingyi-ha/keys/ha_signal_ed25519\n"
        "HA_SHARED_SECRET=\n"
    )
    files = {"ha.env.example": env}
    files["qqbot-arbiter.service"] = f"""[Unit]
Description=QingyiPersonal quorum observer
After=network-online.target

[Service]
User={plan['arbiter_user']}
WorkingDirectory={EXAMPLE_HA}
Environment=HA_ENV_FILE={EXAMPLE_HA}/ha.env
ExecStart=/usr/bin/python3 {EXAMPLE_HA}/arbiter.py
Restart=on-failure
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
"""
    role = "hk" if plan["role"] == "primary" else "us"
    files["qingyi-ha-heartbeat.service"] = f"""[Unit]
Description=QingyiPersonal read-only HA heartbeat
After=network-online.target

[Service]
Type=oneshot
Environment=HA_ENV_FILE={EXAMPLE_HA}/ha.env
ExecStart=/usr/bin/python3 {EXAMPLE_HA}/node_agent.py --role {role}
TimeoutStartSec=60
UMask=0077
"""
    files["qingyi-ha-heartbeat.timer"] = """[Unit]
Description=Poll QingyiPersonal quorum observer

[Timer]
OnBootSec=45s
OnUnitInactiveSec=25s
Unit=qingyi-ha-heartbeat.service

[Install]
WantedBy=timers.target
"""
    return files


def runbook(plan):
    mode = plan["mode"]
    title = MODES[mode][0]
    if mode == "local":
        return """# 本机部署\n\n从安装向导启动后台，登录控制台。重启电脑后可再次打开安装程序，或运行 `python setup.py --start`。\n停止本机后台用向导「停止后台」或 `python setup.py --stop`。\n把配置与数据目录备份到本机受保护的位置。\n"""
    app = plan["app_dir"]
    role = plan["role"]
    start = "sudo systemctl enable --now qqbot.service" if role == "primary" else "sudo systemctl is-active qqbot.service"
    body = f"""# {title}

本节点角色为 {ROLE_LABELS[role]}。先将源码放在 `{app}`。使用已创建的非 root 用户 `{plan['service_user']}` 运行 `python3 setup.py --port 5000`，凭据仅保存在本节点。备节点编排期间选择「只准备备用节点」或省略 `--start`。

```sh
sudo install -m 0644 qqbot.service /etc/systemd/system/qqbot.service
sudo systemctl daemon-reload
{start}
```

如向导已经启动临时实例，先由安装用户运行 `python3 setup.py --stop`，确认完成，再交给 systemd。控制台默认绑定 127.0.0.1。通过 SSH 转发访问，或使用有认证的 HTTPS 反代。日志用 `journalctl -u qqbot.service` 与安装目录 `logs/` 查看。
"""
    if mode in {"pair", "quorum"}:
        body += """
## 验证备份和手动接管

1. 计划切换先停止旧主的 qqbot 和会随旧主工作的 QQ 网关，并阻止它们开机自启。服务失联时从云控制台确认旧主实例已关机，或使用已验证的外部隔离能力。网络超时只用于诊断。
2. 停机后，把旧主的运行时数据目录复制到受限目录，保留原备份。恢复前用 SQLite quick_check 验证数据库、核对备份时间，再恢复到停机的备节点。模型和 QQ 配置以备节点自身的 config.env 为准。QQ 登录资料按官方流程分别登录。
3. 核对旧主已隔离后，在备节点执行 `sudo systemctl start qqbot.service`。进入控制台检查模型配置、最近状态及 QQ 登录。回切前也先停当前活跃节点，再从最新数据恢复。
"""
    if mode == "quorum":
        body += """
## 独立仲裁观察

从源码把 deploy/ha 下的模块放到各节点的 /opt/qingyi-ha。各节点单独保留私有部署文件，把 ha.env.example 调整为权限 0600 的 ha.env，再用带外方式同步同一个至少 32 字节的随机共享密钥。主/备分别导出各自的心跳 unit。仲裁节点只运行 arbiter unit，用 SSH forced-command relay 将心跳转到回环端口。上线前预置 SSH 主机公钥，并用受限 SSH 密钥连接。

模板启用预演模式。心跳仍会记录，动作指令标为模拟。通过现有仲裁 simulate 接口完成演练。要启用真实自动切换，先配置现有备份同步与验证，演练旧主隔离、备节点启动及切回，并由运维人员确认实际防脑裂措施。不同行为网关的启动方式应独立验收。
"""
    return body


def archive(raw):
    plan = validate(raw)
    files = {"README.md": runbook(plan), "deployment.example.json": json.dumps(plan, ensure_ascii=False, indent=2) + "\n"}
    if plan["mode"] != "local":
        files["qqbot.service"] = unit(plan)
    if plan["mode"] == "quorum":
        files.update(quorum_files(plan))
    payload = BytesIO()
    with ZipFile(payload, "w", ZIP_DEFLATED) as output:
        for name, text in files.items():
            output.writestr(name, text)
    return payload.getvalue()
