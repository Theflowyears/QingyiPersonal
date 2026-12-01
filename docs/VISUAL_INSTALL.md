# 可视化安装

从 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases) 下载 Windows 快速开始 EXE、跨平台脚本 ZIP 或白板源码。脚本 ZIP 需要 Python 3.10 或更新版本以及能够下载 Python 依赖的网络。Debian 和 Ubuntu 还需要 python3-venv。

## Windows

在 64 位 Windows 10/11 双击 `QingyiPersonal-v4.2.0-Windows-QuickStart-x64.exe`。程序将内置 Python、运行依赖和后台解包到当前用户的 `%LOCALAPPDATA%\QingyiPersonal\app`，然后打开本机浏览器向导。填写并测试模型 API，设置管理员密码，点击「安装并启动」。等待登录页健康检查通过后，从向导打开控制台或网页私聊。

再次运行同一版本会启动已有实例。配置、数据和日志保存在安装目录。EXE 未签署 Authenticode。下载后可先用发行页的 SHA-256 校验文件。

使用脚本 ZIP 时，解压后双击 `install-windows.cmd`，按同一向导操作。

## Linux

在解压目录运行 bash install-linux.sh。有图形桌面时向导会打开浏览器。

在无桌面的服务器上，通过 SSH 转发安装向导和应用端口。服务器端运行 bash install-linux.sh --no-browser。电脑端建立转发后，打开安装终端显示的完整链接。

    ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 user@server

如果向导中填写了其他 Web 端口，把转发命令里的两个 5000 都替换成该端口。可通过 --wizard-port 指定另一个向导端口。

## 连接模型与 QQ

文本模型填写 OpenAI 兼容基础地址、模型名和密钥。也可登录控制台后在模型配置中填写。配置模型后可正常对话，本地塔罗无需文本模型。

QQ 接入可选。可以填写已有 OneBot v11 服务的正向 WebSocket 地址，也可以上传已经准备好的 [Moonbridge QQ 配置](../desktop/qq_native/README.md)。原生适配器需要已登录的官方 QQ 和匹配当前电脑的控件配置。两者均留空时启用网页直连。通过局域网外的手机访问 PWA 时，应用需要配置 HTTPS 反向代理。

首次安装生成实例自己的 config.env 和 data 目录。再次运行脚本可以启动已有实例。服务日志位于 logs/。向导启动的进程可在关闭向导后继续运行，系统重启后可再次运行启动脚本。

## 校验下载

发行页附 SHA256SUMS.txt。Windows 可用 Get-FileHash，Linux 可用 sha256sum 核对下载的文件。
