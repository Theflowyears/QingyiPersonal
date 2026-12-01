# 日常运维

## 本机启动与重启

在应用目录执行以下命令。Windows 脚本版将 `python3` 换成 `py -3`，EXE 版使用目录内的 `runtime\python.exe` 或双击同一安装包。

```sh
python3 setup.py --status
python3 setup.py --stop
python3 setup.py --start
```

启动回执对应当前目录的实例。浏览器和主机的旧会话不能替代当前启动验证。模型连通和 QQ 收发分别检查。在 `logs/` 查看 `setup_start.log`、`Bot.log`、`Web.log`。启动器本身的记录在 `DATA_DIR/bot_out.log`。

## Linux 云端

通过控制台「部署与备援」下载适合该节点的 unit。选已有的普通服务用户，确保它可写配置和数据。Linux 新部署默认以低权限、回环监听运行。容器与宿主机控制由部署者使用自己的权限体系管理。

```sh
systemctl status qqbot.service --no-pager
journalctl -u qqbot.service -n 100 --no-pager
sudo systemctl restart qqbot.service
```

如果使用原生 QQ，请核对同一用户的图形会话。使用 OneBot 时，查看容器或独立网关提供的登录状态。向导创建的容器使用回环端口。生产需要远程访问时请在回环 Web 端口前准备 HTTPS，单独核对网关访问令牌及网络边界。

## 备份、更新和接管

1. 备份部署侧的 `config.env`、`DATA_DIR` 和 service 文件，保留最初副本。
2. 在隔离目录试恢复。使用 SQLite 的 `quick_check` 核对数据库，不把运行中的裸 WAL 文件当完整备份。
3. 更新代码和依赖后先检查配置，再启动原节点。切换到另一台服务器时先确认旧主和关联 QQ 网关已经隔离。
4. 在当前活跃节点验证 Web、模型、QQ 的实际链路。滚回代码前先保留现场的最新数据。

双机接管或独立仲裁演练按 [部署指南](DEPLOYMENT.md)继续。浏览器生成模板，实际安装、密钥分发、停机隔离和切换均由管理员执行。
