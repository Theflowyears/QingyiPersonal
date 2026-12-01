# QingyiPersonal

> **面向长期交互的连续人格 AI 伴侣平台**：接入标准 OneBot v11 协议与独立 Web/PWA 加密直连通道，将无状态的大语言模型构建为一个**记忆可溯源、情绪有动力学、表达有边界、多节点高可用**的连续个体。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#快速开始)
[![Architecture](https://img.shields.io/badge/Reply%20Pipeline-V3%20Unified-0F766E)](#v3-统一回复流水线与防撞墙设计)
[![Protocol](https://img.shields.io/badge/Ingress-OneBot%20v11%20%2B%20Direct%20PWA-2563EB)](#多通道解耦与三节点高可用容灾拓扑)
[![Tests](https://img.shields.io/badge/Isolated%20Suites-217%20Modules-16A34A)](#工程技术路线图与自动化验证体系)
[![License](https://img.shields.io/badge/License-MIT%20(Original%20Core)-6B7280)](#上游致谢与开源许可)

**设计前提（白板架构）**：本仓库只包含平台内核、记忆/情感/路由引擎、高可用基础设施与管理控制台，**不内置任何部署方的真实角色设定、私人数据或凭据**。具体角色卡、关系、专有词典全部置于部署侧 `DATA_DIR/personas/`，与平台引擎完全解耦。

![运行时架构](docs/architecture.svg)

---

## 核心设计哲学（为什么不是“又一个聊天机器人”）

绝大多数聊天机器人是“单轮提示词 + 滑动窗口拼接”的无状态问答机：换一段上下文就遗忘因果、图一多就张冠李戴、多道安全规则一叠加就彼此撞墙吐出报错或空转。**QingyiPersonal 把连续性、可审计性与故障隔离做进了系统架构**：

| 核心支柱 | 解决的工程问题 | 关键机制与落点 |
|---|---|---|
| **单一写入者认知账本** | 多模块并发改写记忆导致事实污染与幻觉循环 | `self_model.py` + `cognition_writer.py` 全局唯一写入口；证据分层隔离（亲历 / 听说 / 查到 / 推测 / 想象） |
| **Ripple 关联记忆检索** | 单句闲聊实词极少、向量裸搜易串台与乱兜底 | `memory_runtime.py` + `ripple_*.py`（R01–R06 命中→打分→关联边→涟漪扩散→冲突消解） |
| **V3 统一回复流水线** | 多重后置检查互撞、多次 LLM 级联重写拉高延迟 | `reply_postprocess.py` 共享单次改写门 + `reply_policy.py` 统一口径 + `reply_delivery.py` 四路统一出口 |
| **双模全解耦接入** | 单一上游协议停更/掉线导致失联 | `onebot_transport.py`（兼容 NapCat / Lagrange / LLOneBot）与独立 `direct_chat.py`（Web/PWA 零 QQ 依赖） |
| **情感影子与表达门** | 模型表演式情绪与未经授权的人设偏移 | `emotion_shadow.py` 默认旁路观测；`expression_gate.py` 须人工签字+全门锁通过才允许注入 |
| **三节点高可用与自动驾驶** | 单机宕机失联、扫码掉线无人知晓 | `deploy/ha/`（主节点 + 热备 + 独立仲裁防脑裂 + 扫码邮件告警）与 `ops_autopilot.py` |

> **贯穿全局的三条认知公理**：
> 1. **来源不混写**：`utterance`（别人说）≠ `observed`（亲历）≠ `search`（外部查证）≠ `dream`（推测）。
> 2. **意图不冒充结果**：发出投递请求 ≠ 对方已确认收到；工具失败绝不记成完成。
> 3. **宁缺勿滥**：无据经验不编造；被直接提问不沉默吞没；内部机制词永不外泄。

---

## 系统总体架构

```mermaid
flowchart TB
    subgraph Ingress["接入与交互层 (Ingress and UI)"]
        QQ["QQ 客户端 (OneBot v11: NapCat / Lagrange / LLOneBot)"]
        PWA["独立直连 PWA (/admin/chat SSE-like Poll)"]
        CONSOLE["控制台与遥测面板 (/admin/dashboard)"]
        DESK["桌面陪伴端 (desktop/)"]
    end

    subgraph Host["单进程双角色宿主 (launcher.py)"]
        BRIDGE["主控桥接层 (qq_openclaw_bridge.py + workers)"]
        WEB["Web 管理服务 (run_web.py / Flask :5000)"]
    end

    subgraph Engines["核心引擎层 (Core Engines)"]
        CS["对话态与焦点锚定 (conversation_state.py)"]
        PCB["故障隔离上下文装配 (prompt_context_builder.py)"]
        PIPE["V3 统一回复与外发 (reply_postprocess / policy / delivery)"]
        ROUTER["多模型通道与预算调度 (llm_router.py)"]
        MEM["认知账本与 Ripple 检索 (self_model / memory_runtime)"]
        EMO["情感影子与生活线 (emotion_shadow / life_line)"]
    end

    subgraph Storage["持久化与治理层 (Storage and Governance)"]
        DB["SQLite WAL 账本 (认知 / 情感影子 / 关联记忆)"]
        JSON["原子化运行时状态 (latency_stats / prompt_snapshot / life_ambient)"]
        AUDIT["授权账本与发布门禁 (_postdeploy / qingyi_preflight)"]
    end

    QQ -- "反向 WS :3001 (onebot_transport)" --> BRIDGE
    PWA <-- "media_upload + direct_chat 队列" --> WEB
    WEB <-- "原子队列与遥测文件" --> JSON
    CONSOLE <--> WEB
    DESK <--> BRIDGE

    BRIDGE --> CS
    CS --> PCB
    PCB --> ROUTER
    ROUTER --> PIPE
    PIPE --> BRIDGE

    PCB <--> MEM
    PCB <--> EMO
    MEM <--> DB
    EMO <--> DB
    BRIDGE --> JSON
    AUDIT -. "62项回放 + 隔离契约校验" .-> BRIDGE
```

---

## V3 统一回复流水线与防撞墙设计

早期版本中，上下文构建、后置清洗与四条发话出口各自为政，导致“**多道守卫相互否定、单条消息触发多次 LLM 重写、局部读取异常拖垮整条回复、报错信息直接透出**”。V3 重构将回复生命期收束为确定性的五阶段单向管道：

```mermaid
flowchart LR
    IN["入站消息 / 群突发流"] --> S0["1. conversation_state\n180s 短时连续窗 + resolve_focus 防对号入座\nrender_dialogue_stream 去元数据噪点"]
    S0 --> S1["2. prompt_context_builder\n各可选模块独立 try/except 故障隔离\n(群记忆去重 / 2h私聊断层 / 生活线实况 / 成员名册 / Ripple)"]
    S1 --> S2{"3. 快慢路由裁决\n(Ambient / Slow Lookup)"}
    S2 -- "本地缓存命中" --> GEN["4. llm_router 复用连接池生成\n(chat_fast + MIN_GEN_BUDGET_S 保底)"]
    S2 -- "慢查询" --> HOLD["秒级 Hold-Bubble 先接住\n异步 _lookup_then_reply 补发"]
    S2 -- "常规对话" --> GEN
    GEN --> S3["5. reply_postprocess (Stage 1->2->3)\n硬清洗 -> 共享单次改写门 (max_llm_rewrites=1)\n-> 确定性经验守卫 -> reply_policy 统一兜底"]
    S3 --> S4["6. reply_delivery.prepare_outbound_text\n四路统一出口 (群聊 / 群引用 / 私聊 / PWA直连)\n保留 long/task 字节缩进 + 去重/防复读"]
```

### V3 重构关键工程收益

| 改造维度 | 重构前痛点 | V3 工程解法与落点 |
|---|---|---|
| **群聊“对号入座”** | 词法聚类拆碎 `[图片] -> 好肥的大黄 -> 摸摸它` 短突发流 | `conversation_state.py` 新增 `180s` 连续窗补全与 `resolve_focus()` 第三方/媒体焦点注入；`vision_notes.short_caption()` 回写照片主体摘要 |
| **后置重写雪崩** | 归属/复读/去重/表达复核各自调 LLM，延迟飙升且互相清空草稿 | `reply_postprocess.py` 建立唯一共享预算（`max_llm_rewrites=1`），按“归属纠偏 > 聊天记录复读 > 新颖性 > 群表达复核”单次消费；子守卫异常一律 fail-open |
| **故障与恢复口径分裂** | 各模块散落 `TypeError`、`暂时连接不上`、`小状况`、`卡壳` | `reply_policy.py` 统一人设化恢复词表与 `is_degraded_reply()` 哨兵识别，禁止向用户暴露技术异常栈 |
| **多出口行为漂移** | 群发、引用发、私聊、直连各自裁剪，群代码末尾换行曾被误裁 | `reply_delivery.py` 统一四路 `prepare_outbound_text()`，仅当确实命中聊天记录前缀时剥离元数据，严保 `long/task` 字节完整性 |
| **主桥代码高度耦合** | `qq_openclaw_bridge.py` 单体 `11,943` 行、`ask_openclaw` `1,158` 行 | 拆出 `prompt_context_builder.py` 与 `direct_chat_handler.py`，主文件瘦身 **-706 行**，`ask_openclaw` 瘦身 **45.2%（至 635 行）** |

---

## 认知、记忆、情感与生活线技术架构

```mermaid
flowchart TB
    EVT["入站事件 / 视觉笔记 / 生活节拍"] --> SW["单一写入者: self_model.py + cognition_writer.py"]
    SW --> DAG["依赖与失效传播 (invalidation_dag.py / claim_conflicts.py)"]
    DAG --> STORE["SQLite WAL 认知表 (来源标签: experienced / utterance / search)"]

    STORE --> R0["Ripple 关联检索 (R01–R06)\nripple_paths / association_edges / recall_scoring"]
    QUERY["当前发言 + 指代消解"] --> BUDGET{"memory_runtime.recall_for_turn\n动态预算分流"}
    BUDGET -- "日常短寒暄 <=24字" --> FAST["轻量快速通道\n(cand<=48 / max_chars<=900)"]
    BUDGET -- "明确回忆/深聊" --> DEEP["全量涟漪通道\n(cand<=160 / max_chars<=2400)"]
    FAST --> R0
    DEEP --> R0
    R0 --> INJECT["memory_manifest 逐块记账并注入 Prompt"]

    EVT --> LIFE["life_line.py 生活线定时节拍\n(本地作息 + 居住地实时天气 + 周边实况缓存)"]
    LIFE --> SQ["self_query.py 本地优先路由\n(先查生活账本，命中不联网)"]

    EVT --> EMO_OBS["emotion_shadow.py\n持续轨迹观测与效价候选记账"]
    EMO_OBS --> GATE{"expression_gate.py\n人工签字 + 全门锁?"}
    GATE -- "默认关闭 (Shadow)" --> SILENT["仅观测留痕，零行为干预"]
    GATE -- "已授权通过" --> TONE["注入有界表达节奏提示"]
```

---

## 多通道解耦与三节点高可用容灾拓扑

为消除单一上游协议（如 NapCat 停更风险）与单点主机宕机导致的失联风险，平台在传输层与部署层均采用全解耦设计：

1. **协议无关的传输层 (`onebot_transport.py`)**：对上层提供标准事件帧、API 回执相关性追踪（`echo` Future）、指数退避重连与健康统计，兼容所有标准 OneBot v11 实现（NapCat / Lagrange / LLOneBot）；支持 `/admin/api/bot/transport/status` 实时观测。
2. **独立 Web/PWA 加密直连通道 (`direct_chat.py` + `website/chat.html`)**：完全不经过 QQ 与 OneBot 链路，基于增量 `data-msg-id` DOM 协调、快捷键话题胶囊、图床上传（Ctrl+V 贴图）与 Service Worker 离线安装能力，只要核心进程在线即可随时与同一人格大脑无缝对话。
3. **跨区域三节点主-备-仲裁容灾 (`deploy/ha/`)**：

```mermaid
flowchart TB
    ARBITER["独立仲裁节点 (Arbiter Node: deploy/ha/arbiter.py)\nHMAC 签名状态机 / 维护锁 / 防脑裂仲裁 / QR 邮件告警触发"]

    PRIMARY["主运行节点 (Primary Node)\nqqbot + OneBot v11 容器 + Web :5000\n周期写入 node_agent 心跳"]
    STANDBY["热备节点 (Standby Node)\n仅运行环境与同步守护 (qqbot 默认 inactive)"]

    PRIMARY -- "一致性 WAL 热备份 sync_backup.py\n(SQLite 校验 11/11 库)" --> STANDBY
    PRIMARY <-- "HMAC 签名心跳 & 探活" --> ARBITER
    STANDBY <-- "HMAC 签名心跳 & 对端探活" --> ARBITER
    ARBITER -- "双侧确认主节点失联且无维护锁\n下发唯一 Epoch 接管令牌" --> PROMOTE["promote_us.py\n热备节点原子拉起接管 + qr_email_alert 通知重扫 QQ"]
```

> **安全边界**：发布与灰度运维前通过维护锁（`maintenance on/off`）隔离部署重启窗口，防止仲裁机误判；严格保护主节点 OneBot 容器登录态与设备指纹不被自动脚本重启覆盖。

---

## 多模型路由与延迟预算

全部模型通道均通过环境变量或管理台 `/admin/dashboard` 热配置（见 [`.env.example`](.env.example)），内置 HTTP Keep-Alive 连接池复用、令牌与费用对账：

| 通道用途 | 路由策略与容错 | 延迟与体验红线 |
|---|---|---|
| **主力文本 / 多模态视觉** | OpenAI 兼容接口（非思考快车道 `chat_fast=True` 默认开启） | 首气泡预算目标 `<= 2.5s`（预算耗尽后主通道仍按超时完整生成）；群裁决后生成超时下限 `MIN_GEN_BUDGET_S >= 6.0s` |
| **深度推理 / 成篇长文** | 独立 `deep/long` 通道，失败自动顺次降级至备胎及主力通道 | 优先秒回 Hold-Bubble 接住请求，后台完整交付 |
| **记忆摘要 / 群压缩** | 独立低成本后台通道 | 全异步后台运行，绝不阻塞前台聊天热路径 |
| **绘图 / 视频 / 周易占卜等** | 工具路由（`toolkit` / `draw_flow` / `bili`）异步调度 | 点名委派（Owed）保障必达交货；闲聊顺嘴查静默入库不刷屏 |
| **实时引擎遥测** | `/admin/api/bot/pipeline/telemetry` | 实时聚合均值/峰值延迟、群私聊 Prompt 字节规模与居住地环境态至总览面板 |

---

## 代码库结构与核心模块总览

| 目录 / 核心模块 | 规模 / 职责定位 |
|---|---|
| `bot/` | **175 个 Python 模块** —— 对话核心引擎 |
| ├─ `qq_openclaw_bridge.py` | 入站分发、群裁决、`ask_openclaw`（`649L`，总计 `11,613L`）、后台 Worker 协调 |
| ├─ `reply_policy.py` / `reply_postprocess.py` / `reply_delivery.py` | **V3 回复内核**：统一恢复口径、共享单改写门、四路统一外发准备 |
| ├─ `prompt_context_builder.py` / `conversation_state.py` | 故障隔离上下文拼装、`180s` 突发流锚定与第三方焦点防对号入座 |
| ├─ `onebot_transport.py` / `direct_chat.py` / `direct_chat_handler.py` | 协议无关 OneBot v11 传输适配器与支持崩溃恢复的独立 Web/PWA 直连服务端 |
| ├─ `self_model.py` / `cognition_writer.py` / `cognition_runtime.py` / `invalidation_dag.py` | 认知账本、命题来源绑定、实时认知编排（M07/M08/L01–L03/G02–G04）与矛盾失效 DAG |
| ├─ `memory_runtime.py` / `ripple_*.py` / `group_memory_store.py` | Ripple 关联记忆扩散检索、动态预算与群/私长期压缩记忆 |
| ├─ `emotion_*.py` / `affect_engine.py` / `expression_gate.py` / `life_line.py` | 情绪动力学只读影子观测、分人短期情绪与表达门接管、`life_line` 香港生活实况感知 |
| ├─ `ops_autopilot.py` / `qingyi_preflight.py` / `phase_audit.py` | 巡检自动驾驶、只读基线审计与在线沙箱契约预检 |
| `website/` | **22 个 Python 模块** + 原生现代化前端（控制台 V2、直连 PWA `/admin/chat`、配置向导 `/setup`、贴图/文风/模型热管理） |
| `deploy/ha/` | **7 个高可用模块** —— 跨机仲裁机、防脑裂 Epoch 围栏、心跳守护、一致热备同步与二维码失联邮件提醒 |
| `desktop/` | 跨平台桌面陪伴端与内置的 [Moonbridge QQ 原生适配器](desktop/qq_native/README.md) |
| `plugins/dsh-qingyi/` | [DeepSeek Harness 组合包](plugins/dsh-qingyi/README.md)，提供本机后台探测和控制台入口 |
| `tests/` | 隔离回归与浏览器验收测试（使用 `unittest`，支持无真实凭据运行） |
| `docs/` | 详细架构说明（[ARCHITECTURE.md](docs/ARCHITECTURE.md)、[OPERATIONS.md](docs/OPERATIONS.md)、[CONFIGURATION.md](docs/CONFIGURATION.md)、[人格内核路线.md](docs/人格内核路线.md)） |

---

## 工程技术路线图与自动化验证体系

### 技术演进阶段

| 阶段 | 核心交付内容 | 当前状态 |
|---|---|---|
| **Stage 0** | 统一证据模型、单一写入者认知账本、事件/范围/撤回契约 | ✅ 已落地并锁入隔离契约门禁 |
| **Stage 1** | 自传体记忆、逐命题来源、矛盾裁决与 `invalidation_dag` 失效传播 | ✅ 已落地并全回归通过 |
| **Stage 2** | 情感动力学影子模式 + 效价候选记账 + 表达门人工签字灰度 | ✅ 影子模式长期运行中 |
| **Stage 3a** | Ripple R01–R06 关联记忆检索全链接入（含权限隔离与预算控制） | ✅ 已落地并接入热路径 |
| **Dialogue V2 & Reply V3** | `180s` 焦点锚定防对号入座、V3 单改写门与统一外发管道、直连 PWA V2、控制台引擎遥测 | ✅ 已全量验证并投产运行 |
| **HA Failover** | OneBot 传输解耦、三节点主-备-仲裁容灾与二维码失联 SMTP 告警 | ✅ 已投入生产备援运行 |
| **Ops Autopilot & Audit** | 自动驾驶巡检、独立 62 项能力回放评估、72 项任务目录审计 | ✅ 全绿通过 |
| **Stage 3 实时表达接管** | 实时语气门（`expression_gate` + `affect_engine` + `cognition_runtime`）已由人工签字（`mode=direct`）接入线上生成链路；底层影子内核（`emotion_shadow_v2.db`，`expression_control=False`）按契约永久保持只读解耦与可追溯重放 | ✅ 实时人工签字接管运行中（可在 `/admin/api/bot/qingyi/stage3-signoff` 随时撤回）；影子内核恒保持只读解耦 |

### 自动化测试与上线门禁

```bash
# 1. 全量隔离回归测试（自动注入独立临时 DATA_DIR 与全套存储环境，绝不污染本地真实数据）
python tests/run_all.py

# 2. 阶段 0+ 61 项独立子进程沙箱契约验证
python -m unittest -v tests.test_stage0_contracts

# 3. 含无头 Chrome 控制台 / 能力面板 / 情绪大盘多视口零溢出浏览器验收
EMOTION_BROWSER_TEST=1 CAPABILITY_BROWSER_TEST=1 python tests/run_all.py test_console_browser test_emotion_browser test_capability_browser

# 4. 生产部署后契约重绑与 62 项能力回放门禁
python _postdeploy.py
python bot/qingyi_preflight.py --profile isolated --json
```

---

## 人格包白板约定

平台与具体人设的唯一接口契约位于 `DATA_DIR/personas/`：

```text
DATA_DIR/personas/
├── active.py (或 whale_persona.py)  # 可导出 PERSONA_CORE / VOICE_LOCK / CATCHPHRASES / CHAT_RULES / build_persona_block()
└── persona_dict.txt                 # 可选社群自定义分词词库
```

- 缺省字段由平台中性规则自动补齐；缺失人格包时自动回落至中立通用的 AI 助手设定并打印显式告警日志。
- 具体角色档案、群成员称呼映射及历史回忆库均属于部署方运行时资产，不随源码进入公开仓库。

---

## 快速开始

Windows x64 可从 [GitHub Releases](https://github.com/Theflowyears/QingyiPersonal/releases) 下载 `QingyiPersonal-v4.2.0-Windows-QuickStart-x64.exe`。双击后在浏览器里填模型 API、测试连接和设置管理员，再启动本机后台。发行页也提供 Windows/Linux 脚本部署 ZIP 和白板源码。QQ 接入可选，支持已有 OneBot 网关和已配置的 [Moonbridge QQ](https://github.com/Theflowyears/MoonbridgeQQ)。详见 [可视化安装](docs/VISUAL_INSTALL.md)。

> 脚本部署需要 **Python 3.10+**。Windows EXE 自带 Python 和项目运行依赖。Docker 仅用于容器式 QQ 网关。使用模型对话时需配置自己的兼容 API。

### 方式一：一键脚本初始化（推荐）

```bash
git clone https://github.com/Theflowyears/QingyiPersonal.git
cd QingyiPersonal
python setup.py --napcat --start
```

1. `setup.py` 自动创建独立虚拟环境、安装依赖、生成安全随机管理员凭据与 `config.env`，并可选拉起带固定 MAC 的 OneBot 容器。
2. 浏览器打开管理台 `/setup` 快速配置向导：**测试模型连通性 → 扫码接入 QQ（或直接使用 `/admin/chat` 独立直连频道） → 进入控制台查看引擎遥测**。

### 方式二：手动配置与启动

```bash
cp .env.example config.env
# 按需填写 config.env 中的模型 Key、通道地址与管理凭据（详见 docs/CONFIGURATION.md）
python launcher.py
```

**运行时参数优先级**：`data/control-v4/settings.json`（管理台实时热更新） `>` `config.env`（启动环境配置） `>` 代码安全默认值。

---

## 工程红线

1. **登录态至上**：任何升级或热发布脚本严禁自动重启运行中的 OneBot / NapCat 容器，保护设备指纹与在线状态。
2. **数据只增备份不覆写**：发布流程绝不覆盖部署侧 `config.env` 与 `DATA_DIR/`；改动存储前优先一致性热备与校验。
3. **授权边界物理隔离**：人格接管、表达门开启与阶段推进由独立授权账本裁决，代码层面不可自我越权。
4. **记忆纯洁性**：系统运维指令、部署元信息、异常栈及机制标记（如 `[[查:...]]`）严禁写入角色长期记忆或外发给用户。
5. **实证优先**：未接入回归测试、未过孤立契约门禁的逻辑一律视为未验证；测试与线上监测结果如实落盘上报。
6. **公私仓库边界**：个人数据、私钥、真实账号与部署端人格内容严禁进入平台主仓库或公共远端。

---

## 上游致谢与开源许可

- **上游基座**：本项目脱胎于 [CeylanCLC/agent-qq-sandbox-bot](https://github.com/CeylanCLC/agent-qq-sandbox-bot)（其原始代码版权及许可证条款归原仓库 CeylanCLC 所有）。
- **原创许可**：QingyiPersonal 原创与完全重写的引擎模块（认知账本、Ripple 检索、情感影子、V3 回复流水线、独立直连 PWA、三节点 HA 容灾、自动化审计与重制管理控制台等）采用 [MIT License](LICENSE) 开源。
- **免责声明**：本软件按“现状（AS-IS）”提供；对话输出均由大语言模型与规则引擎生成，不构成任何事实保证或专业建议。

---

*连续性不是修辞，而是可验证的系统架构。*
