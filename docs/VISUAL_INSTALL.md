# 可视化安装

## Windows

打开 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases)，下载 Windows x64 QuickStart EXE 或跨平台安装 ZIP。EXE 内含 Python 和应用依赖。下载后可按同期 `SHA256SUMS.txt` 核对。ZIP 解压后运行 `install-windows.cmd`，需要能执行的 Python 3.10 或更新版本。

在浏览器向导选「本机」。可以使用「生成管理员密码」，先复制保存再继续。选「DeepSeek」会补全接口和模型，只需粘贴供应商签发的 API 密钥。安装前可测试，安装时会验证已填写的模型。其他 OpenAI 兼容供应商可以复制接口地址并自动读取可用模型。只想先启动后台时选「先安装，稍后配置模型」。[从零启动与备援配置](DEPLOYMENT.md)

## Linux

```sh
bash install-linux.sh
# 无图形桌面
bash install-linux.sh --no-browser
```

无图形桌面使用 SSH 转发。打开终端打印的完整地址。Ubuntu/Debian 上需要匹配的 `python3-venv`。

## 连接 QQ

在安装向导选择接入方式。已经安装后可在控制台「模型配置 → QQ 连接引导」或 `/admin/connections` 更改。保存后在安装向导点「重启后台」。systemd 实例由服务管理员重启。

| 情况 | 操作 | 程序会完成 |
|---|---|---|
| 先试用聊天 | 选「先用网页私聊」 | 启动后台并提供网页聊天入口 |
| 本机已有网关 | 选「自动连接本机 QQ 网关」 | 从常用本机端口或本机 NapCat 配置查找候选。只有一个候选时自动选中，保存前核验协议和登录状态 |
| 网关已经装好，自动查找未命中 | 选「导入 NapCat 网关配置」，选择 `onebot11*.json` | 读取已启用的正向 WebSocket 监听端口和令牌。如果有效配置有多项，选要使用的服务 |
| 已配置 Moonbridge QQ | 导入 Moonbridge JSON，在同一个图形会话登录官方 QQ | 校验文件并保存到实例的数据目录 |
| 网关在另一台机器 | 选择手动连接并从网关面板复制正向 `wss://` 地址及令牌 | 从 QingyiPersonal 所在节点核验连接 |

自动发现针对**运行后台的机器**。例如浏览器在 Windows，向导跑在云服务器时，自动发现看到的是云服务器的本机网关。若 NapCat 配置在自定义目录，可启动向导前设置 `NAPCAT_CONFIG_DIR` 或直接导入文件。已找到端口后仍会发送只读的 OneBot 查询核验。首次安装网关和手机 QQ 登录按平台步骤完成。[NapCat 官方安装文档](https://napneko.github.io/) · [Moonbridge QQ 准备步骤](../desktop/qq_native/README.md)

## 模型和 API 怎么填

**接口地址**是程序请求供应商的入口。**模型 ID**是供应商为模型分配的名称。**API 密钥**用于授权与计费，在模型供应商的控制台创建。先选供应商，再填写该供应商的密钥。测试连接发送短文本，请求可能计费。接口支持列模型时可以点「读取可用模型」。

| 我想用的功能 | 在哪里填 | 需要哪类接口 |
|---|---|---|
| 文字聊天 | 安装向导或控制台「模型配置 → 文本对话」 | OpenAI 兼容 Chat Completions。DeepSeek 模板填写密钥即可 |
| 看图、识字、识别陌生表情包 | 视觉识别 | 支持图片输入的 Chat Completions。所选文本模型支持图片时可先沿用 |
| 看懂视频 | 视频理解 | 支持项目视频输入格式的多模态模型。可按需配置独立账号和额度 |
| 整理聊天记录 | 记忆摘要 | Chat Completions。可先使用文本模型 |
| 生成长文和故事 | 深度模型，按需设置长文备用模型 | 支持较长输出的 Chat Completions |
| 把语音消息转成文字 | 语音识别（ASR） | DashScope 兼容语音识别模型和 `wss://` 地址 |
| 让助手把回复念出来 | 语音合成（TTS） | 语音合成供应商接口和密钥 |
| 画图 | 图像生成 | 供应商图像生成接口。首选和备用各自配置 |

如果测试显示 `401`，检查密钥是否有效。 `403` 通常需要给密钥开通模型访问权限。 `404` 核对接口地址和模型 ID。 `429` 检查额度与限流。更换供应商时，重新填写对应密钥。[DeepSeek 接入文档](https://api-docs.deepseek.com/quick_start/agent_integrations/) · [配置变量参考](CONFIGURATION.md)

## 部署与备援

新版源码在安装向导和 `/admin/deployment` 都提供配置导出。本机和单云机适合首次使用。双机以人工接管为准，三机先部署独立仲裁演练，再由运维验证真实隔离与回切。发行附件可能落后于主分支，功能以对应版本的说明为准。

配置和数据由实例目录管理。更新前备份 `config.env` 与 `DATA_DIR`，导出的拓扑指南留在部署侧。
