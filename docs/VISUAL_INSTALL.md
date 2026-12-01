# 可视化安装

## Windows

打开 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases)，下载 Windows x64 QuickStart EXE 或跨平台安装 ZIP。EXE 内含 Python 和应用依赖。下载后可按同期 `SHA256SUMS.txt` 核对。ZIP 解压后运行 `install-windows.cmd`，需要能执行的 Python 3.10 或更新版本。

浏览器向导里选部署方式、设置管理员密码、填写模型并测试连接，随后启动后台。QQ 配置可先留空。安装目录、控制台和模型的使用方式见 [从零启动与备援配置](DEPLOYMENT.md)。

## Linux

```sh
bash install-linux.sh
# 无图形桌面
bash install-linux.sh --no-browser
```

无图形桌面使用 SSH 转发。打开终端打印的完整地址。Ubuntu/Debian 上需要匹配的 `python3-venv`。

## 部署与备援

新版源码在安装向导和 `/admin/deployment` 都提供配置导出。本机和单云机适合首次使用。双机以人工接管为准，三机先部署独立仲裁演练，再由运维验证真实隔离与回切。发行附件可能落后于主分支，功能以对应版本的说明为准。

配置和数据由实例目录管理。更新前备份 `config.env` 与 `DATA_DIR`，导出的拓扑指南留在部署侧。
