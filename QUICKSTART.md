# 快速上手

## Windows

从 [发行页](https://github.com/Theflowyears/QingyiPersonal/releases) 下载对应版本的 Windows x64 快速开始 EXE。双击，从浏览器选择「本机」，配置管理员和模型，然后启动。使用源码可以双击 `install-windows.cmd`。源码版需要 Python 3.10 或更新版本。

## Linux

运行 `bash install-linux.sh`。无桌面的服务器加 `--no-browser`，在电脑上通过 SSH 转发访问所显示的地址。Python 需要能创建 venv。

## 初次配置

在向导测试 OpenAI 兼容文本模型，选择已有 QQ 网关或原生适配器。只用网页私聊时，QQ 配置可留空。启动后打开 `/admin/chat`。喜欢先了解运行状况时进入 `/admin/dashboard`。

于同一目录执行 `setup.py --status`、`--start` 或 `--stop`，使用对应平台的 Python。在 Linux 云服务器长期运行时，从向导下载服务模板并交给 systemd。单机、双机和三台云服务器完整步骤见 [部署与备援](docs/DEPLOYMENT.md)。
