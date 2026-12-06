# 部署与可选多节点扩展指南

QingyiPersonal **初始默认只需要一台电脑或一台 Linux 云服务器**即可完整运行。多机热备与三节点仲裁完全是**可选的后期扩展**，无需在首次安装时准备多台机器。

---

## 一、默认起步：本机电脑运行（推荐个人试用）

- **Windows**：从 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases) 下载 `QingyiPersonal-*-Windows-QuickStart-x64.exe` 直接双击，按浏览器向导在 5 分钟内完成安装与模型/QQ 配置。默认释放到 `%LOCALAPPDATA%\QingyiPersonal\app`，后续双击目录里的 `start.bat` 即可一键启停并直达控制台。
- **源码 / 脚本 ZIP**：Windows 运行 `install-windows.cmd`，Linux 桌面环境运行 `bash install-linux.sh`。向导会自动创建独立环境、写入 `config.env`（绝不覆盖已有配置），并等待 `startup.json` 启动回执确认控制台可访问。
- **管理进程**：可用浏览器向导或新版控制台右上角状态，或在安装目录运行 `setup.py --status` / `--start` / `--stop`。关闭浏览器不会停掉已经启动的后台。

---

## 二、默认云端：一台 Linux 云服务器（推荐 24h 在线）

只需一台主流 Linux 云服务器（Ubuntu 22.04/24.04、Debian 12 等）和 Python 3.10+（Debian/Ubuntu 需 `python3-venv`）：

1. 准备拥有目标目录写权限的非 `root` 用户（例如 `qingyi`），将源码放到目标目录（如 `/opt/qqbot`）。
2. 执行 `bash install-linux.sh`：无桌面或 SSH 会话会自动附加 `--no-browser` 并输出一条 `ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 <user>@<服务器IP>` 隧道命令。在自己电脑终端建立隧道后打开向导链接。
3. 在向导「STEP 01 运行方式」保持默认选中的 **「一台云服务器运行」**，确认安装目录和用户名后点「按当前选项下载服务指南 ZIP」导出定制好的 `qqbot.service` 与操作清单；也可等安装后在控制台 `/admin/deployment` 随时导出。
4. 完成后若已在向导拉起过临时实例，先执行 `python3 setup.py --stop` 停止临时进程，再交给 `systemd` 接管开机自启：
   ```sh
   sudo install -m 0644 qqbot.service /etc/systemd/system/qqbot.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now qqbot.service
   sudo systemctl status qqbot.service
   ```
5. 控制台默认仅监听回环 `127.0.0.1:5000`。建议通过 SSH 隧道访问，或在其前方配置带 TLS 的反向代理（Nginx / Caddy）。定期备份 `config.env` 和 `DATA_DIR`。

---

## 三、进阶可选：自定义两台或三台云服务器高可用扩展

当你日后购买了第二、第三台云服务器并希望配置灾备接管时，可以在控制台 **「部署与扩展」（`/admin/deployment`）** 或安装向导展开 **「进阶自定义」** 按需要生成对应服务模板。

### 方式 A：两台云服务器（一主一备手动热备）

为主机与备机分别选择 `role=primary` 和 `role=standby` 下载模板。备机可使用向导或 `setup.py` 初始化配置但**不会开机自启**（`WantedBy=multi-user.target` 已省略，防双活冲突）。

1. **停旧主再切换**：先停止旧主的 `qqbot.service` 及随主跑的 QQ 网关（并 `disable`），若旧主失联务必通过云厂商控制台确认其已关机或已被隔离，不要仅凭网络超时误判。
2. **恢复数据到备机**：将旧主运行时数据目录完整备份到受限目录，用 SQLite `quick_check` 校验完整性并核对备份时间后恢复到备节点目录（保留备机自己的 `config.env`、`startup.json`、`.startup-stop`、`deployment.json` 与独立的 QQ 登录会话文件）。
3. **启动备节点**：执行 `sudo systemctl start qqbot.service`，登录控制台核对模型、QQ 状态与实际消息收发。

### 方式 B：三节点独立仲裁（主节点 + 备节点 + 独立第三台仲裁机）

内部协议沿用 `hk`（主）、`us`（备）、`au`（仲裁）三个角色代号，部署节点地理位置完全由你自己决定。两台业务机分别导出主/备模板，第三台只运行仲裁观察与 SSH relay：

1. 将源码 `deploy/ha/` 目录部署到各节点的 `/opt/qingyi-ha/`，将导出包中的 `ha.env.example` 复制为权限 `0600` 的 `ha.env`，并通过独立安全通道在三台机器写入相同的随机 ≥32 字节 `HA_SHARED_SECRET`。
2. 两个业务节点各配置受限心跳 SSH 密钥；仲裁机在对应公钥的 `authorized_keys` 中限制 forced-command：`/usr/bin/python3 /opt/qingyi-ha/relay_cli.py`。上线前预先将仲裁机公钥写入业务节点 `known_hosts`。
3. 仲裁机安装导出的 `qqbot-arbiter.service`，业务机各安装 `qingyi-ha-heartbeat.service` 与 `.timer`。
4. 导出模板默认开启 `HA_PREVIEW_ONLY=1` 与 `AUTO_FAILOVER=0`（只演练记录心跳，不执行自动动作）。确认备份恢复、旧主外部隔离与 QQ 登录接管逻辑均经运维演练验收后，再按实际环境决定是否放开自动切换。

---

## 四、冷启动与常见问题排查表

| 现象 | 排查方法 |
|---|---|
| 端口被占用 | 在安装目录运行 `setup.py --status`；如旧实例仍在运行先用原方式停止，或换用新端口（如 `5001`）。 |
| EXE 进度条走完未自动弹浏览器 | 查看桌面/后台是否有终端或提示框打印的 `http://127.0.0.1:.../#...` 链接，手动复制进浏览器即可。 |
| Web 后台启动失败 | 依次检查安装目录下的 `logs/setup_start.log`、`logs/Web.log` 和 `logs/Bot.log`。 |
| 控制台能打开但 AI 不回复 | 进入「模型配置」或 `/setup`，检查接口地址、模型 ID、API Key 是否填写正确并点「测试请求」。 |
| QQ 网关连接失败 / 需要扫码 | 打开 `/admin/connections` 展开 NapCat 教程检查 4 项清单：确认选的是「WebSocket 服务器」而非客户端、端口/Token 一致且已用 WebUI 扫码。 |
| 重启系统后打不开面板 | 本机安装重新双击 `start.bat`（或 QuickStart EXE）；Linux 云服务器检查 `systemctl status qqbot.service`。 |

更多参数与日常运维请参阅 [配置变量参考](CONFIGURATION.md) 与 [日常运维指南](OPERATIONS.md)。
