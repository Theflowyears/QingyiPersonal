# 从零启动与备援配置

## 先准备本机运行

从对应发行附件下载 Windows 快速开始 EXE，或将源码解压到自己有写权限的位置。Windows 脚本版和 Linux 需要 Python 3.10 或更新版本。Linux 准备好 `python3-venv`。先用网页私聊验证模型和后台，再增加 QQ 通道，这样每一步的故障都能单独定位。

### Windows

- EXE 默认安装在 `%LOCALAPPDATA%\QingyiPersonal\app`。同版双击会重新打开浏览器向导并沿用已有配置。
- 脚本版双击 `install-windows.cmd`，或运行 `py -3 -X utf8 setup.py --gui --wizard-port 0`。自动选择向导端口。应用端口在表单中设置。
- 向导支持打开部署设置、保存配置和等待本实例启动回执。要关后台，点「停止后台」，或在应用目录用对应 Python 运行 `setup.py --stop`。关闭浏览器会保留已启动的后台。
- EXE 无需另装 Python。Windows 系统仍需要能运行 x64 应用和 .NET Framework。不同版本放在不同目录，替换前先保存原实例配置和数据。

### Linux

启动 `bash install-linux.sh`。无图形桌面加 `--no-browser`，按 README 的 SSH 转发说明打开链接。用自定义应用或向导端口时，两端转发端口均同步调整。初次安装失败先核对 `python3 -m venv` 和软件源。重新打开同一目录会保留配置。

## 一台 Linux 云服务器

1. 准备能写入应用目录的非 root 服务用户。将源码放到目标目录。从安装向导选择「一台 Linux 云服务器」，输入实际目录和用户，下载 ZIP。
2. 以服务用户完成应用初始化。可通过界面配置，也可运行 `python3 setup.py` 创建环境后在后台配置模型。保留生成的管理员凭据。
3. 临时向导实例经 `python3 setup.py --stop` 停止后，按 ZIP 安装 `qqbot.service`。检查 `systemctl status qqbot.service` 和应用目录的 `logs/`。
4. 通过 SSH 转发访问控制台。面向公网的站点在回环 Web 端口前配置 HTTPS 反向代理。定期备份 `config.env` 和 `DATA_DIR`，在独立目录试恢复。

## 两台 Linux 云服务器

为主机和备机分别填写角色，两次下载对应的服务文件。备节点可以直接用安装向导里的「只准备备用节点」，该流程生成本机配置并准备依赖。备节点的 systemd unit 供人工启动。

计划切换先停止旧主服务及关联的 QQ 网关，关闭旧主自动启动。若旧主失联，通过云控制台确认它已断电或已被外部隔离。网络探测失败只能作为故障线索。

旧主停止后，在受限目录备份运行时数据。保留备机自己的 `config.env` 和 QQ 登录配置，验证源备份时间、数据库完整性，再恢复到停止的备机目录。注意 `startup.json`、`.startup-stop` 和 `deployment.json` 属于各节点自身的管理信息。用 `sudo systemctl start qqbot.service` 人工接管，然后在新主核对模型、QQ 登录和实际收发。回切需先隔离当前活跃节点并备份最新数据。

## 三节点独立仲裁

两台业务机分别导出主、备文件。第三台只装仲裁和 SSH relay。旧实现内部使用固定角色 `hk`、`us`、`au`，它们分别对应主节点、备节点和仲裁节点，地理位置由部署者决定。

1. 将源码 `deploy/ha/` 中的模块放在各节点的 `/opt/qingyi-ha/`，并把 `ha.env.example` 的所需字段写入各机权限 0600 的 `ha.env`。用独立渠道分发相同的随机 HMAC 密钥。
2. 两个业务节点各配置受限的心跳 SSH 密钥。仲裁端对相应公钥设置 SSH forced command `/usr/bin/python3 /opt/qingyi-ha/relay_cli.py`。先带外核对仲裁机 SSH 主机公钥，写入业务机用于运行心跳的账户的 `known_hosts`。
3. 在仲裁机按导出的 `qqbot-arbiter.service` 启动回环监听；业务机各装自己的 `qingyi-ha-heartbeat.service` 和 `.timer`。在受控环境验证主备上报、观测过期和 `simulate` 路径。例子中的域名须换成实际使用的地址。
4. 模板默认 `HA_PREVIEW_ONLY=1`、`AUTO_FAILOVER=0`，业务进程不执行演练指令。后台「部署与备援」可读取本机最近一次已收到的回执，若 Web 服务用户无法读取回执，需要由运维在本机指定可读的 `HA_OBSERVATION_FILE`。
5. 真正自动切换还需独立的旧主隔离措施、经过恢复验证的同步备份，以及符合所用 QQ 网关的启动和登陆方案。既有自动切换组件的生产启用应由运维在演练后完成。任何节点的控制台均显示本机读取到的状态。

## 冷启动与故障表

| 现象 | 先检查 |
|---|---|
| 端口被占用 | 查看当前目录的 `setup.py --status`。已有旧版进程时用其原方式停止。新实例可换端口。 |
| EXE 向导没有弹出 | 看是否有 Windows 提示窗口，复制里面的回环链接到浏览器。脚本版会在终端打印链接。 |
| Web 后台启动失败 | 查 `logs/Web.log`，再查 `logs/setup_start.log` 和 `data/bot_out.log`。 |
| 浏览器能登录，模型不能回复 | 在模型页检查基础地址、模型名、API 密钥和测试结果。空模型配置可经 `/setup` 补齐。 |
| QQ 请扫码 | 先确认所选网关及客户端。原生模式在已登录的官方客户端图形会话中运行。 |
| 系统重启后无法访问 | 本机从原目录重新启动。Linux 主节点核对 systemd 的启用状态和日志。 |
| 导出后仲裁无回执 | 核对两个定时器、受限 SSH 连接、共享密钥及仲裁回环端口。 |

更多细节见 [模型和运行参数](CONFIGURATION.md) 与 [日常运维](OPERATIONS.md)。
