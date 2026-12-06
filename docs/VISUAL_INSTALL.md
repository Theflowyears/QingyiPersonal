# 可视化安装与零基础接入指南

本文面向首次安装 QingyiPersonal 的使用者，详细说明 Windows QuickStart EXE、Linux 脚本安装、Sanctum 部署向导、NapCat / OneBot v11 从零对接，以及各类大模型 API 填写方式。

## 一、Windows 安装

1. 前往 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases) 下载 **`QingyiPersonal-*-Windows-QuickStart-x64.exe`**（或跨平台 `setup.zip`）。下载后可核对同期 `SHA256SUMS.txt`。
2. **EXE 版（零依赖推荐）**：内含独立 CPython 3.14 运行环境与全部依赖，无需单独装 Python。双击 EXE 后会出现蓝色安装进度窗，自动释放至 `%LOCALAPPDATA%\QingyiPersonal\app` 并创建开始菜单快捷方式，随后自动在浏览器打开安装向导。
   - **同版本再次双击**：跳过解压，直接打开浏览器向导或重启服务。
   - **新版本原地升级**：检测到旧版本目录时，会弹窗询问是否原地安全升级——选择「是」会备份旧程序文件并**严格保留** `config.env`、`data/`、`logs/`、`memory/`、`personas/`、`share/` 不被覆盖。
   - **日常快速启动**：进入安装目录直接双击 **`start.bat`**，会自动拉起后台（如果还没初始化会自动转入安装向导）并打开 Sanctum 控制台。
3. **ZIP / 源码版**：解压到有写权限的目录后，双击 **`install-windows.cmd`**。若未安装 Python 3.10+，脚本会检测并询问是否通过 `winget` 一键安装 Python 3.14。

## 二、Linux 与一台云服务器安装

初始只需准备 **1 台** 具有 Python 3.10+ 和 `python3-venv` 的主机：

```sh
bash install-linux.sh
```

- **自动识别 SSH / 无桌面环境**：通过 SSH 登录云服务器执行 `bash install-linux.sh` 时，脚本会自动加上 `--no-browser`，并在终端直接打印一条 **SSH 端口转发命令**（例如 `ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 user@服务器IP`）。在自己电脑另开终端执行转发后，浏览器访问 `http://127.0.0.1:8765/#...` 即可操作同一套可视化界面。
- **长期后台托管**：在向导第 1 步选「一台云服务器运行」，点「按当前选项下载服务指南 ZIP」得到针对你目录和用户定制的 `qqbot.service`；安装完毕后执行 `python3 setup.py --stop` 停止向导临时进程，再交给 `systemctl enable --now qqbot.service`。
- **常用终端参数**：`bash install-linux.sh --start` / `--stop` / `--status` / `--cli`（无向导纯命令行初始化）。

## 三、手把手从零连接 QQ（NapCat / OneBot v11）

在安装向导第 4 步「选择聊天通道」（或安装后控制台 `/admin/connections`）可以配置 QQ 连接。向导已内置**原理图、教程标签页、一键拉起 NapCat Docker 与 `onebot11.json` 模板生成器**。

### 先搞懂一句话

QQ 客户端本身不直接连 AI，需要一个支持 **OneBot v11 协议** 的网关在中间转发消息。本项目使用 **正向 WebSocket**，也就是说：**网关（如 NapCat）开一个本地服务端端口（常见 `3001`），QingyiPersonal 主动去连接它。**

### 场景 1：只想先试用 AI 聊天（最简单）

选择 **「网页私聊（免 QQ）」**，留空 QQ 配置即可完成安装。打开 `/admin/chat` 就能图文/语音对话；以后随时都能进入 `/admin/connections` 补连 QQ。

### 场景 2：Windows 本机从零安装 NapCat

1. 打开 [NapCat 官方安装文档](https://napneko.github.io/guide/boot/Shell) 下载 Windows 一键包（推荐 NapCat.Shell），解压并启动。
2. 用浏览器访问控制台终端提示的 WebUI 地址（默认 `http://127.0.0.1:6099/webui`，登录密钥在 NapCat 启动黑框中打印），用手机 QQ 扫码登录（建议使用小号）。
3. 在 NapCat WebUI 左侧依次点 **「网络配置 → 新建 → WebSocket 服务器」**：
   - 类型务必选 **WebSocket 服务器**（**切勿选「WebSocket 客户端」**）。
   - **Host** 填 `127.0.0.1`（若跨机或容器填 `0.0.0.0`），**Port** 填 `3001`。
   - **消息格式** 保持 `Array`，勾选打开 **「启用」** 开关，并建议设置一串 `Token`（访问令牌）后保存。
4. 回到 QingyiPersonal 安装向导：
   - 选 **「自动连接 NapCat → 重新查找」**（向导会自动扫描 `NapCat\config\onebot11*.json` 与本机 3001/3000/6700/8080 端口，且在服务端安全签名 Token，不会回显明文密钥）；
   - 若把 NapCat 放在自定义文件夹，选 **「导入 NapCat 配置」** 上传对应的 `onebot11.json` 即可。
5. 点 **「检查网关与登录」**，提示「已核验 QQ 登录，可接入」即成功。

### 场景 3：Linux 云服务器从零拉起 NapCat（Docker 一键）

1. 确保云服务器已装 Docker（未装可执行 `curl -fsSL https://get.docker.com | sh`）。
2. 在安装向导第 4 步展开教程 → 切到 **「Linux / 云服务器 Docker 一键」**，点击 **「一键拉起 NapCat Docker 容器」**（或使用终端执行 `python3 setup.py --napcat`）。
   - 向导会自动在 `data/napcat/config/onebot11.json` 生成带随机 Token 的 `3001` 正向 WebSocket 配置，并以固定 MAC 地址创建容器（保护设备指纹、**绝不重启或重建已存在的 `napcat` 容器**）。
3. 在自己电脑另开终端转发 `6099` 端口：`ssh -L 6099:127.0.0.1:6099 user@服务器IP`，浏览器访问 `http://127.0.0.1:6099/webui` 用手机 QQ 扫码。
4. 扫码后回到向导点「重新查找 → 检查网关与登录」，看到账号尾号在线即可保存启动。

### 场景 4：Lagrange / LLOneBot / Moonbridge / 远程网关

| 网关类型 | 怎么配 | 向导里选哪一项 |
|---|---|---|
| Lagrange.OneBot / LLOneBot | 在配置中启用正向 WebSocket 服务（ForwardWebSocket，`127.0.0.1:3001`） | 「自动连接本机」或「手动填 WS 地址」输入 `ws://127.0.0.1:3001` 与 Token |
| 网关在另一台服务器 | 在网关侧挂 HTTPS / WSS 反代并配置强 Token | 「手动填 WS 地址」填入 `wss://你的域名` 与 Token |
| Moonbridge QQ（官方客户端直连） | 在同一桌面登录官方 QQ，按 [Moonbridge 步骤](../desktop/qq_native/README.md) 准备配置 JSON | 「导入 Moonbridge QQ 配置」 |

> 向导还提供 **「一键生成 onebot11.json 模板」** 工具：可直接复制/下载完整配置，或一键把随机生成的地址与 Token 同步填入手动连接输入框。如果探测失败，向导下方会按连接拒绝 / Token 401-403 / 握手异常给出具体排查建议。

## 四、大模型和 API 怎么填

在向导第 3 步选好供应商预设（DeepSeek、阿里云百炼、硅基流动 SiliconFlow、Moonshot / Kimi、本机 Ollama 或任意 OpenAI 兼容接口）后，粘贴 **API 密钥** 并点击「测试模型连通性」。测试与读取模型列表可能会产生极少量按量计费。

| 功能模块 | 在哪里配置 | 接口说明 |
|---|---|---|
| 文字日常聊天 | 安装向导或控制台「模型配置 → 文本对话」 | OpenAI 兼容 Chat Completions（先配好这一个就能畅聊） |
| 看图、识字、识别陌生表情包 | 「模型配置 → 视觉识别」 | 支持图片输入的视觉模型（所选文本模型支持多模态时可暂留空） |
| 看懂视频 | 「模型配置 → 视频理解」 | 支持视频输入的多模态模型 |
| 记忆摘要 | 「模型配置 → 记忆摘要」 | Chat Completions（不填则自动沿用文本模型） |
| 深度长文 | 「模型配置 → 深度长文」 | 擅长长输出/推理的模型（可配独立长文备用链） |
| 语音转文字（ASR）/ 语音合成（TTS） | 「模型配置 → 语音与图像」 | DashScope 兼容接口与密钥 |
| 图像生成 | 「模型配置 → 语音与图像」 | 对应画图模型接口与密钥 |

常见状态码排查：`401` 密钥无效或过期；`403` 密钥未开通对应模型权限或余额不足；`404` 接口地址或模型 ID 拼写错误；`429` 触发速率限制。更多参数说明见 [配置变量参考](CONFIGURATION.md) 与 [单机及多节点部署指南](DEPLOYMENT.md)。
