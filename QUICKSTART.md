# 五分钟零基础快速上手

完全不懂代码也没关系。按下面 **5 分钟节奏**走完，你就能在自己电脑或一台云服务器上把 QingyiPersonal 跑起来，体验新版 Sanctum 控制台、PWA 网页私聊与 QQ / NapCat 对话。

---

## 第 1 分钟：下载并打开安装向导

### 方案 A：Windows 个人电脑（推荐萌新，免装 Python）

1. 打开 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases)，下载最新的 **`QingyiPersonal-*-Windows-QuickStart-x64.exe`**。
2. 直接双击运行：它会弹出蓝色进度窗自动解压自带 Python 与全部依赖到 `%LOCALAPPDATA%\QingyiPersonal\app`，并自动打开浏览器安装向导（以后出新版双击也可保留数据原地升级）。
3. 如果下载的是源码压缩包或 `setup.zip`，解压到纯英文或普通目录后双击 **`install-windows.cmd`**（没有装 Python 时按提示按 `Y` 会自动通过 `winget` 安装）。以后日常启动可以直接双击 **`start.bat`**。

### 方案 B：Linux / 云服务器（一台机器即可，免折腾多机）

1. 克隆或解压项目后，在项目目录执行：
   ```sh
   bash install-linux.sh
   ```
2. 如果你是通过 SSH 连云服务器（没有桌面浏览器），脚本会自动识别并打印一条 **SSH 端口转发命令**（例如 `ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 user@服务器IP`）。在**自己电脑**新开终端执行那条命令，再把终端打印的 `http://127.0.0.1:8765/#...` 完整链接粘贴到本机浏览器打开。

---

## 第 2 分钟：选运行方式 + 生成管理员密码

在浏览器向导（Sanctum 安装页面）里按顺序填两项：

1. **运行方式（默认二选一即可）**：
   - **本机电脑运行**（Windows 个人电脑默认选中）：就在当前电脑运行，双击就开。
   - **一台云服务器运行**（Linux 云服务器默认选中）：24 小时在线，之后可点「下载服务指南 ZIP」交给 `systemd` 开机自启。
   > 两台热备或三节点独立仲裁属于进阶可选功能，折叠在「进阶自定义」里，完全可以先单机跑通、日后需要时再在控制台「部署与扩展」里随时配置。
2. **管理员密码**：点「一键生成强密码」→「复制账号和密码」，存到记事本或密码管理器里。

---

## 第 3 分钟：填入 AI 对话模型 API

1. 在「连接模型 API」下拉框选择你使用的供应商（如 **DeepSeek**、**阿里云百炼 / 通义千问**、**硅基流动**、**Kimi** 或本机 **Ollama**），向导会自动填好接口地址与推荐模型名。
2. 粘贴该平台申请到的 **API Key**，点「测试模型连通性」，看到成功提示即可（也可以先选「先安装，稍后在控制台配置模型」跳过，装完进控制台再填）。

---

## 第 4 分钟：网页私聊 or 接入 QQ（含 NapCat 零基础说明）

- **只想先快速聊天（最省事）**：保持默认的 **「先用网页私聊（免 QQ）」**，直接跳到第 5 分钟点击安装！装好随时能在控制台 `/admin/connections` 补连 QQ。
- **想接 QQ 私聊 / 群聊（从零连 NapCat）**：记住一句话——**QQ 网关端开启「正向 WebSocket 服务器（默认 127.0.0.1:3001）」，QingyiPersonal 主动连过去**。
  - **Windows**：下载官方 [NapCat.Shell](https://napneko.github.io/guide/boot/Shell) 解压启动，打开 `http://127.0.0.1:6099/webui` 用手机 QQ 扫码登录；在 NapCat WebUI 左侧「网络配置 → 新建 → **WebSocket 服务器**」（注意千万不要选「WebSocket 客户端」），Port 填 `3001`、打开「启用」。然后回到安装向导选「自动连接 NapCat → 重新查找」。
  - **Linux Docker**：向导面板内置了 **「一键拉起 NapCat Docker 容器」** 按钮与模板生成器 `onebot11.json`；拉起后用 `ssh -L 6099:127.0.0.1:6099 user@服务器IP` 打开 `http://127.0.0.1:6099/webui` 扫码，再点「重新查找」即可识别。
  - **Lagrange / LLOneBot / 其他 OneBot v11**：在网关启用正向 WebSocket 服务，在向导选「手动填 WS 地址」输入 `ws://127.0.0.1:3001`（如设置了 Token 请保持一致）并点「检查网关与登录」。

---

## 第 5 分钟：启动并打开新版 Sanctum 控制台

点击页面底部的 **「一键安装并启动服务」**，等待进度条走完：

- 点 **「打开 Sanctum 新版控制台」**（`/admin/dashboard`）登录刚才保存的管理员账号密码，查看健康状态、修改人格设定、表情库或模型矩阵。
- 点 **「打开 PWA 网页私聊」**（`/admin/chat`）立刻开始图文语音对话（可安装为桌面/手机 PWA）。
- 平时常用启停命令（在安装目录执行，`start.bat` 亦可直接双击启动并打开控制台）：
  ```sh
  python3 setup.py --status   # 查看状态（Windows 源码用 py -3 setup.py --status）
  python3 setup.py --start    # 后台启动
  python3 setup.py --stop     # 安全停止
  ```

Linux 长期托管及后续可选双机/三机备援详见 [部署与备援指南](docs/DEPLOYMENT.md)，更多接口与 OneBot 细节见 [可视化安装指南](docs/VISUAL_INSTALL.md)。
