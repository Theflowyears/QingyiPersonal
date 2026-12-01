# QingyiPersonal

一个可以在自己电脑或 Linux 云服务器运行的 AI 伴侣平台。网页私聊、QQ 私聊和 QQ 群聊共用模型配置、对话策略与记忆内核。公开版本提供中性默认设定，角色卡和运行数据由部署者在本机配置。

- 网页私聊入口是 `/admin/chat`，可配合 HTTPS 安装为 PWA。
- QQ 可选择 OneBot v11 或内置的 [Moonbridge QQ 原生适配器](desktop/qq_native/README.md)。
- 控制台管理模型、角色、记忆、通道和运行状态。部署指南位于「服务与运维 → 部署与备援」。
- [DeepSeek Harness 组合包](plugins/dsh-qingyi/README.md)提供本机 Web 状态和入口，聊天服务由 QingyiPersonal 后台运行。

## 我该选哪种部署

| 手头有的设备 | 选择 | 启动方式 | 接管方式 |
|---|---|---|---|
| 一台自己的 Windows 或 Linux 电脑 | 本机 | 浏览器向导或脚本 | 重新启动本机后台 |
| 一台 Linux 云服务器 | 单台云服务器 | systemd，控制台经 SSH 转发或 HTTPS | 在原机重启或备份恢复 |
| 两台 Linux 云服务器 | 双机手动备援 | 主机开机启动，备节点只准备配置 | 确认旧主隔离并恢复备份后人工接管 |
| 两台运行服务器和独立第三台 | 三节点仲裁演练 | 两个运行节点加一个仲裁观察节点 | 模板先核对心跳、演练切换。自动切换另行验收 |

可从安装前的浏览器向导生成指南与服务模板。安装后也可在 `/admin/deployment` 预览和下载。导出动作本身只生成文件，由管理员在目标节点安装。

## Windows 本机快速开始

1. 在 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases) 下载对应版本的 Windows x64 QuickStart EXE，核对发行页的 SHA-256。该 EXE 内含 Python 和后台依赖。
2. 双击，浏览器会打开本机部署向导。选「本机」，设置管理员密码，填写模型 API 的基础地址、模型名和密钥。可以先用「测试模型」，也可以稍后在控制台配置。
3. 点击「安装并启动」。从向导打开控制台或网页私聊。初次试用时，QQ 接入可以留空。
4. Windows 快速开始 EXE 默认使用 `%LOCALAPPDATA%\QingyiPersonal\app`。配置在 `config.env`，数据和日志通常在 `data/` 与 `logs/`。

电脑重启后，再次运行同版本 EXE 启动已有实例。新版源码向导提供「停止后台」。使用发行版时以附件随附的说明为准，GitHub 主分支可能比发行附件更新。跨版本更新前请备份配置和数据。

想使用源码版或脚本 ZIP 时，安装 Python 3.10 或更新版本，解压到当前用户可写的目录，然后双击 `install-windows.cmd`。源码版可使用以下命令。

```powershell
py -3 setup.py --gui --wizard-port 0
py -3 setup.py --status
py -3 setup.py --stop
```

## Linux 与云服务器

准备 Python 3.10 或更新版本和对应的 venv 支持。Ubuntu/Debian 用户通常需要 `python3-venv`。第一次脚本安装需要网络下载依赖。相同版本的已验证环境会在冷启动时复用。

```sh
bash install-linux.sh
# 无桌面的服务器
bash install-linux.sh --no-browser
```

无桌面时，保持服务器上的向导运行，从自己电脑通过 SSH 转发后打开终端显示的完整链接。示例沿用向导端口 8765 和后台端口 5000。

```sh
ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 operator@server.example.com
```

设置单机或备援时，按下载的指南使用非 root 服务用户。若先在向导启动了临时后台，使用 `python3 setup.py --stop` 停止后再由 systemd 接管。多节点准备步骤、端口修改、备份恢复和仲裁模板见 [部署指南](docs/DEPLOYMENT.md)。

## 模型、QQ 和角色

- **模型** 使用 OpenAI 兼容接口。基础地址通常以 `/v1` 结尾，示例用 `https://api.example.com/v1`。文本模型负责日常对话，视觉、摘要和长文通道按需配置。
- **网页私聊** 登录 `/admin/chat` 即可使用。公网或异地手机访问通过自己的 HTTPS 反代。控制台和服务端口默认绑定回环。
- **OneBot v11** 在向导填已部署网关的正向 WS 地址及访问令牌。向导也可以仅启动网页后台。已有网关的登录与升级由部署者管理。
- **Moonbridge QQ** 可在向导导入校验过的配置。需要同一用户图形会话中的已登录官方 QQ。可用范围取决于客户端控件和平台。私聊或群聊之后请以接收端为准做实机验收。[独立仓库](https://github.com/Theflowyears/MoonbridgeQQ)
- **角色与数据** 按 [配置参考](docs/CONFIGURATION.md)部署到自己实例的 `DATA_DIR/personas/`。配置、账号、模型密钥、真实群聊和备份按部署数据管理。

## 检查启动、修改配置与恢复

```sh
python3 setup.py --status
python3 setup.py --start
python3 setup.py --stop
```

上述命令操作当前源码目录的实例。Windows 脚本版用 `py -3`。由 systemd 管理的服务用 `systemctl status/start/stop qqbot.service`。需要查看监听端口、重登或失败原因时，从 `logs/setup_start.log`、`logs/Bot.log` 和 `logs/Web.log` 开始。

Web 就绪证明访问到本实例。模型可用性通过测试请求判断，QQ 是否在线通过通道状态和实际收发判断。升级和切换前备份 `config.env` 与 `DATA_DIR`。两台服务器之间的网络超时无法单独证明旧主已停止。

## 代码和验证

| 路径 | 职责 |
|---|---|
| `setup.py`、`launcher.py`、`deploy/` | 首次配置、启动器、安装包及 Linux 部署模板 |
| `bot/` | 私聊、群聊和网页共用的模型、记忆、情绪及动作编排 |
| `website/` | 控制台、PWA、配置与部署向导 |
| `desktop/qq_native/` | Moonbridge QQ 可访问性适配器 |
| `deploy/ha/` | 现有三节点心跳、仲裁和备份恢复组件 |
| `plugins/dsh-qingyi/` | DeepSeek Harness 组合包与本机状态工具 |

```sh
python3 tests/run_all.py
python3 tests/run_all.py test_deployment_startup test_launcher_lifecycle test_setup_wizard test_ha_failover
```

测试入口为每组测试准备独立 data 目录。Windows 和 Linux 启动路径的验收应分别运行。源码文档可从 [架构](docs/ARCHITECTURE.md)、[部署](docs/DEPLOYMENT.md)与 [运维](docs/OPERATIONS.md)开始阅读。

## 许可

许可和上游署名见 [LICENSE](LICENSE)。应用如需 QQ 登录，按腾讯官方客户端的正常流程完成。
