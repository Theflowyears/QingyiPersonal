# QingyiPersonal for DeepSeek Harness

在 DeepSeek Harness 里查询本机 QingyiPersonal 的 Web 后台状态，并打开控制台与网页私聊。
`qingyi_status` 只访问指定端口的 `127.0.0.1` 登录页。状态 `web_ready` 表示登录页可达，QQ 连接和模型可用性请在 QingyiPersonal 控制台查看。

## 安装

从 QingyiPersonal 的 GitHub 发行页下载 DSH 组合包，或在 DSH 市场设置中添加发行页提供的插件索引。
从本地仓库安装可运行：

```text
dsh plugin --profile web add ./plugins/dsh-qingyi
```

安装后启动对应 profile，可以询问「检查本机 QingyiPersonal 的控制台」。自定义端口可在提问中指定。
QingyiPersonal 后台由 Windows 快速开始包或脚本安装。模型密钥和 QQ 登录信息在 QingyiPersonal 自己的控制台配置。
