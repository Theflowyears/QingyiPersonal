# QingyiPersonal

一个可以在自己电脑或 Linux 云服务器运行的 AI 伴侣平台。网页私聊、QQ 私聊和 QQ 群聊共用模型配置、对话策略与记忆内核。公开版本提供中性默认设定，角色卡和运行数据由部署者在本机配置。

- 网页私聊入口是 `/admin/chat`，可配合 HTTPS 安装为 PWA。
- QQ 可选择 OneBot v11 或内置的 [Moonbridge QQ 原生适配器](desktop/qq_native/README.md)。
- 控制台管理模型、角色、记忆、通道和运行状态。部署指南位于「服务与运维 → 部署与备援」。
- [DeepSeek Harness 组合包](plugins/dsh-qingyi/README.md)提供本机 Web 状态和入口，聊天服务由 QingyiPersonal 后台运行。

[快速部署](#我该选哪种部署) · [架构图与核心算法](#系统架构与核心算法) · [代码和验证](#代码和验证)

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
2. 双击，浏览器会打开本机部署向导。选「本机」，设置管理员密码，也可以由向导生成一串并复制保存。选 DeepSeek 时，向导会带入接口地址和文本模型，粘贴供应商签发的 API 密钥即可。
3. 点击「安装并启动」。向导会验证已填写的文本模型。从向导打开控制台或网页私聊。想用 QQ 时选「自动连接本机 QQ 网关」，或者安装后从「配置模型与 QQ」进入。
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

- **模型** 文本模型负责日常对话。DeepSeek 模板自动填写地址和模型。其他供应商可复制 OpenAI 兼容地址和密钥，再点「读取可用模型」或填写模型 ID。视觉、视频、长文、摘要及语音的用途和填写方法见 [可视化安装指南](docs/VISUAL_INSTALL.md)。
- **网页私聊** 登录 `/admin/chat` 即可使用。公网或异地手机访问通过自己的 HTTPS 反代。控制台和服务端口默认绑定回环。
- **OneBot v11** 优先用向导的自动发现。它在后台所在机器查找常用本机端口和受支持的 NapCat 配置。导入 `onebot11*.json` 会自动读取端口和访问令牌。远程或其他自定义网关可展开手动连接。安装 QQ 网关及手机确认登录按网关指引完成。安装后可在 [QQ 连接引导](docs/VISUAL_INSTALL.md#连接-qq)调整。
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

## 系统架构与核心算法

### 1. 运行架构与消息入口

```mermaid
flowchart LR
    QQ["QQ 私聊 / 群聊"] --> Ob["OneBot v11 正向 WebSocket"]
    QQ --> Native["Moonbridge QQ<br/>官方客户端可访问性"]
    Browser["Web 私聊 / 管理员"] --> Web["Web 进程<br/>控制台与 PWA API"]
    Web --> Queue[("直连待办和消息历史")]
    Ob --> In["QQ 事件归一化<br/>会话分流与去重"]
    Native --> In
    Queue --> Direct["直连 Worker<br/>附件处理与语音转写"]
    In --> Bot["Bot 进程<br/>共享对话管线"]
    Direct --> Bot
    Bot --> Models["模型路由与本地工具"]
    Bot <--> Data[("近期历史 / 记忆证据 / 认知账本")]
    Bot --> Deliver["QQ 回执或 PWA 完成记录"]
    Web <--> Files[("配置与运行状态")]
    Bot <--> Files
    Launcher["Launcher<br/>实例锁与子进程管理"] --> Web
    Launcher --> Bot
```

QQ 私聊会合并短时间内同一联系人发来的片段。群聊先拆出提及、引用和附件，再按说话人、收件对象和会话组织事件。PWA 在后台独立领取请求。三条入口沿用各自的身份和可见范围，进入同一套回复编排。部署者配置了主人 QQ 身份时，PWA 可沿用对应私聊的连续记忆。[QQ 运行时](bot/ceylan_runtime.py) · [私聊批处理](bot/private_inbox.py) · [直连处理](bot/direct_chat_handler.py)

### 2. Dialogue V2 / Reply V3 回复流水线

```mermaid
flowchart TB
    Turn["当轮消息、说话人、被引用消息、附件"] --> Focus["Dialogue V2<br/>解析指代、问题焦点和接话对象"]
    Focus --> Intent{"匹配到可直接交付的任务？"}
    Intent -->|是| Tool["本地任务逻辑<br/>天气、牌阵、表格等按各自接口取数"]
    Intent -->|进入生成| Context["按场景组装提示<br/>身份、当轮证据、记忆、语气"]
    Context --> Model["文本 / 视觉 / 长文通道"]
    Model --> Draft["Reply V3<br/>归属、语义对齐、复读和表达复核"]
    Tool --> Plan["通道投递<br/>清洗、分气泡、记录结果"]
    Draft --> Plan
    Plan --> Receipt["回执与近期上下文"]
```

| 阶段 | 算法与行为 | 实现 |
|---|---|---|
| 会话焦点 | 结合本轮正文、显式称呼、引用和近期轮次解析谁在说、问的是谁、接的是哪一句，并由确定性算法绑定群聊多人活动与改口 | [conversation_state.py](bot/conversation_state.py) · [dialogue_semantics.py](bot/dialogue_semantics.py) · [群聊人物与话题识别](docs/群聊人物与话题识别.md) |
| 本地任务 | 天气先确定地点归属，问「你那边」时先答角色所在地，再按条件补充对方所在地的关照。塔罗抽牌与排阵在本地执行 | [共享回复入口](bot/qq_bridge/tool_requests.py) · [local_weather.py](bot/local_weather.py) |
| 多模态输入 | 用 QQ 消息段和表情包标识区分附件类型。复用已知表情含义，结合当轮文字判断表达意图。读字或辨认细节等任务保留原图 | [QQ 消息解析](bot/qq_bridge/group_ingress.py) · [视觉摘要](bot/vision_notes.py) |
| 模型路由 | 日常文本、视觉、视频、摘要与长文使用各自的模型配置。群聊快回复可给模型与备用请求共享时间预算，显式长文走独立预算 | [llm_router.py](bot/llm_router.py) |
| 成稿与投递 | 候选由 [听弦重排](bot/tingxian/__init__.py) 结合便携文风索引与证据过滤，后处理按优先级检查归属、接话和重复，通常共享至多一次模型改稿。QQ 通过发件箱和回执记录提交结果，PWA 事务化完成对应请求 | [reply_postprocess.py](bot/reply_postprocess.py) · [conversation_delivery.py](bot/conversation_delivery.py) |

<details>
<summary>查看 PWA 请求的重启恢复状态图</summary>

```mermaid
stateDiagram-v2
    state "待领取" as Pending
    state "Worker 已领取" as InFlight
    state "已保存回复" as Done
    state "已记录错误" as Error
    [*] --> Pending
    Pending --> InFlight: 事务认领
    InFlight --> Done: 写入气泡并移除待办
    InFlight --> Pending: 认领超时后重试，最多两次
    InFlight --> Error: 处理失败或耗尽恢复次数
    Done --> [*]
    Error --> [*]
```

PWA 将用户消息和待办一起持久化。音频经转写后回填原消息，后续作为本轮输入参与回复。仅有音频且转写未得到文本时，会直接给出重试提示。崩溃恢复以待办状态为准，进程中断可能导致模型请求重跑。[direct_chat.py](bot/direct_chat.py) · [direct_chat_handler.py](bot/direct_chat_handler.py)

</details>

### 3. 分层记忆与 Ripple 检索

```mermaid
flowchart LR
    Short["近期回合、引用、群内滚动摘要"] --> Ctx["本轮上下文"]
    Events["原始事件与工具回执"] --> Ledger[("SQLite 认知账本")]
    Ledger --> M["情景化与记忆巩固"]
    M --> R01["R01<br/>按会话、时间、有效性筛选"]
    Ledger --> R01
    R01 --> R02["R02<br/>投影类型化关联边"]
    R01 --> R03["R03<br/>多线索加权初召回"]
    R02 --> R04["R04<br/>一跳扩展，按原始来源去重"]
    R03 --> R04
    R04 --> R05["R05<br/>辨认矛盾与证据状态"]
    R05 --> R06["R06<br/>编排证据片段与溯源"]
    R06 --> Ctx
```

- **近期上下文和长期证据**分别服务于接话与回忆。近期轮次、群内摘要和认知账本走各自的读写路径。命中群聊记忆时按允许的会话范围读取。摘要长度、检索条数、提示词字符预算分别由不同环节控制。[近期历史](bot/history_log.py) · [群记忆](bot/group_memory_store.py) · [认知账本](bot/self_model.py)
- **多线索打分**为 `3 × 实体 + 2 × 人物 + 1 × 时间 + 2 × 词法覆盖`。未指定时间窗口时，新近程度按七天半衰期衰减。有显式时间窗口时，优先按查询时间范围筛选。分数相同时按发生时间和对象 ID 排序。[recall_scoring.py](bot/recall_scoring.py)
- **联想扩展与证据状态**先以检索种子扩展一跳。每个种子最多扩展四个邻居，回复热路径还按场景收紧总额。同一事件的复述共享根来源。最终按亲历、对方转述、外部查询、推断等类型渲染，保留冲突和读取降级状态。[ripple_paths.py](bot/ripple_paths.py) · [ripple_evidence.py](bot/ripple_evidence.py)
- **按场景分配召回**。默认短闲聊、普通对话、明确回忆分别使用 2、4、8 条检索预算。对应的一跳扩展总额为 1、2、4，最终可注入的记忆文本预算为 900、2000、2400 字符。[memory_runtime.py](bot/memory_runtime.py)

### 4. 认知、情绪与主动对话

```mermaid
flowchart LR
    Signals["实际来信、送达结果、工具和生活线事件"] --> Evidence["事件与证据记录"]
    Evidence --> Mind["认知循环<br/>M07/M08 情景化与巩固<br/>L01–L03 反思、修订、关系<br/>G02–G03 注意力与草稿"]
    Signals --> Affect["实时情绪、分人态度与生活线"]
    Mind --> Scene["当轮场景和真实素材"]
    Affect --> Scene
    Scene --> Auth{"运行时表达授权"}
    Auth -->|已启用| Tone["供回复使用的语气线索"]
    Auth -->|未启用| Observe["影子观测与审计"]
    Scene --> Topic["主动话题、私聊与签名候选"]
    Topic --> Out["各通道发送路径"]
    Out --> G04["G04 动作记录、外发结果与回执"]
    G04 --> Evidence
```

`cognition_runtime.py` 按周期将对话事件沉淀成情景、关系与目标，并把外发结果关联到动作记录。实时情绪融合当前刺激和近期分人态度。表达授权决定实时语气是否进入回复，控制台分别显示线上表达状态和影子内核状态。主动起话题从当下时段、时效、来源和近期已用主题中挑选素材，避免同一情节换词重发。[认知编排](bot/cognition_runtime.py) · [情绪状态](bot/affect_engine.py) · [生活线](bot/life_line.py) · [表达授权](bot/expression_gate.py)

### 5. 云端拓扑与接管

```mermaid
flowchart TB
    Wizard["部署向导 / 控制台"] --> One["单台<br/>本机恢复、备份还原"]
    Wizard --> Two["双机<br/>隔离旧主，人工恢复与接管"]
    Wizard --> Three["三节点<br/>预览、部署、演练"]
    Three --> Arb["独立仲裁节点<br/>验签、心跳与 HTTPS 探测"]
    Active["主节点<br/>服务和数据备份"] -->|签名心跳| Arb
    Backup["备节点<br/>数据恢复与就绪校验"] -->|签名心跳| Arb
    Active -->|备份复制并校验| Backup
    Arb -->|接管指令与 epoch| Backup
    Arb -->|当前主权与隔离指令| Active
```

单机按服务重启和数据备份恢复。双机以人工确认旧主隔离为接管前提。三节点自动接管需要独立仲裁、主节点心跳或服务异常、连续外部探测失败，以及备节点探测不可达和恢复就绪同时满足。接管推进 `epoch`，节点拒绝更旧的指令。切回要求确认当前运行方已停机。向导生成三节点模板时默认先演练。[部署指南](docs/DEPLOYMENT.md) · [仲裁状态机](deploy/ha/arbiter.py) · [节点执行器](deploy/ha/node_agent.py)

## 代码和验证

| 路径 | 职责 |
|---|---|
| `setup.py`、`launcher.py`、`deploy/` | 首次配置、启动器、安装包及 Linux 部署模板 |
| `bot/` | 私聊、群聊和网页共用的模型、记忆、情绪、群聊话题（`group_thread.py`）、听弦候选重排（`tingxian/`）与模块化 QQ 桥接（`qq_bridge/`） |
| `website/` | 控制台、PWA、群聊标注训练台（`ceylan_dashboard_group_thread.py`）、配置与部署向导 |
| `desktop/qq_native/` | Moonbridge QQ 可访问性适配器 |
| `deploy/ha/` | 现有三节点心跳、仲裁和备份恢复组件 |
| `plugins/dsh-qingyi/` | DeepSeek Harness 组合包与本机状态工具 |

```sh
python3 -m pip install -r requirements.txt -r desktop/requirements.txt
python3 tests/run_all.py
python3 tests/run_all.py test_deployment_startup test_launcher_lifecycle test_setup_wizard test_ha_failover
```

全量 CI 安装后台和桌面测试依赖，再由 `tests/run_all.py` 为每组测试启动独立进程和数据目录。Linux 另用 systemd 实测文件写入边界和 SQLite WAL。公开源码用合成帧验证桌宠选帧逻辑，实际画面与素材许可检查需要本地素材包。Windows 和 Linux 启动矩阵构建脚本安装包，检查首次启动、停止、重启和部署配置。[全量回归](.github/workflows/tests.yml) · [启动矩阵](.github/workflows/startup.yml)

继续阅读 [架构与数据流](docs/ARCHITECTURE.md)、[部署](docs/DEPLOYMENT.md) 和 [运维](docs/OPERATIONS.md)。

## 许可

许可和上游署名见 [LICENSE](LICENSE)。应用如需 QQ 登录，按腾讯官方客户端的正常流程完成。
