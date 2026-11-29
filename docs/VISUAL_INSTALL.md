# 可视化安装

从 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases) 下载带部署向导的 ZIP，解压到普通用户可写的目录。安装程序需要 Python 3.10 或更新版本，以及能够下载 Python 依赖的网络。Debian 和 Ubuntu 还需要 python3-venv。

## Windows

双击 install-windows.cmd。浏览器会打开部署向导。设置管理员密码后点击「安装并启动」，等待登录页健康检查完成。

## Linux

在解压目录运行 bash install-linux.sh。有图形桌面时向导会打开浏览器。

在无桌面的服务器上，通过 SSH 转发安装向导和应用端口。服务器端运行 bash install-linux.sh --no-browser。电脑端建立转发后，打开安装终端显示的完整链接。

    ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 user@server

如果向导中填写了其他 Web 端口，把转发命令里的两个 5000 都替换成该端口。可通过 --wizard-port 指定另一个向导端口。

## 连接模型与 QQ

文本模型填写 OpenAI 兼容基础地址、模型名和密钥。也可登录控制台后在模型配置中填写。配置模型后可正常对话，本地塔罗无需文本模型。

QQ 接入可选。填写已有 OneBot v11 服务的正向 WebSocket 地址和对应访问令牌。留空时只启用网页直连。手机从局域网外打开 PWA 时，应用需要在用户自己的反向代理后提供 HTTPS。

首次安装生成实例自己的 config.env 和 data 目录。再次运行脚本可以启动已有实例。服务日志位于 logs/。向导启动的进程可在关闭向导后继续运行，系统重启后可再次运行启动脚本。

## 校验下载

发行页附 SHA256SUMS.txt。Windows 可用 Get-FileHash，Linux 可用 sha256sum -c SHA256SUMS.txt 核对 ZIP。
