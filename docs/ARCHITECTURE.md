# 架构与数据流

## 运行平面

系统总览、回复流水线、记忆检索、认知反馈与高可用拓扑见 [README 架构图](../README.md#系统架构与核心算法)。

QQ 通道可接 OneBot v11 正向 WebSocket，也可用 [Moonbridge QQ](../desktop/qq_native/README.md) 从官方客户端桌面会话读取事件。Bridge 在入口完成去重、发送者忽略和群黑名单判断。Web 直连通过持久化队列交给同一个 Bot 进程，纯 Web 部署可独立启动。

群内摘要、原始会话流水和认知证据各有独立的存储与读取用途。群黑名单同时约束入口、运行任务、状态读写和遥测。

## 对话与投递

`launcher.py` 持有实例锁，负责启动和回收 Bot 与 Web 子进程。QQ
接入、入站去重和并发上限由 `bot/ceylan_runtime.py` 管理。`bot/qq_bridge/` 按职责拆分为入站、生成、投递、记忆与工具子模块，`bot/qq_openclaw_bridge.py` 作为兼容外观入口保留 QQ 协议、会话分流和既有导入契约。

- 私聊由 `bot/private_inbox.py` 合并短时间内的片段，并按会话顺序处理。
- `bot/reply_prompt.py` 组装稳定身份、当前场景、证据和最终消息。
  `bot/reply_review.py` 处理归属、复读及亲历来源检查。
- 群聊人物、活动与改口绑定由 [group_thread.py](../bot/group_thread.py) 执行（详见 [群聊人物与话题识别](群聊人物与话题识别.md)），轨迹留存、人工标注与热更新词典由 [group_thread_store.py](../bot/group_thread_store.py) 管理。
- 候选生成与文风/证据重排由 `bot/tingxian/`（配合便携文风索引 `tingxian-assets/dialogue-zh.f32.gz`）负责，并在解析异常或截断 JSON 信封时回退安全重建。
- Dialogue V2 / Reply V3 的复核与改稿在后处理共享预算内只调用一次模型（`reply_postprocess.py`），并在短聊首条预算耗尽后回退本地规则。
  `bot/history_log.py` 增量维护近期会话索引，并在流水轮转或被其他进程更新时重建。
- PWA 直连（`direct_chat.py`）保留持久化 `in_flight` 队列。Worker 异常退出后，过期认领最多重入队两次，超限记录失败。已配置对应主人 QQ 身份时，直连沿用该私聊的连续记忆。
- `cognition_runtime.py` 周期驱动 M07/M08/L01-L03/G02-G04 闭环，并在保持纯契约模块无 I/O 不变性的前提下接通实时回复与外发回执确认。
- 悄悄话和愿望留言在一次落盘中写入可见消息与待答请求。回复成功后原子出队，
  失败时按顺序重试，终止失败保留在控制台的计数中。每条愿望有独立对话。
- B 站评论和字幕并行读取，分别记录失败。聊天转发的观看笔记保留原会话及采集事件，
  自主浏览的笔记按原有规则选入公共知识库。
- 群聊统一解析 OneBot 数组和 CQ 字符串的提及、引用与附件。跨收件人的片段不合并，
  引用优先读本群缓存。塔罗、周易和运势由本地算法直接交付，天气直取数据服务，
  CSV 和 XLSX 在服务端统计。原始视频走配置好的视频模型，智能体备用默认关闭。
- 表情包优先复用本地含义和人工校准。混合图文按图选材，表情包含义与实拍原图
  可在同一轮使用。主动要求读字或辨认细节时仍保留原图。
- 明确的长文请求使用独立的生成预算，QQ 投递优先顺着段落分条。日常亲密语气继续
  匹配当前场景与对话对象。工具调用日志通过原子替换保留并发结果。
- 控制台使用横向工作区导航，保留既有会话认证、观察员权限与后台接口。
- `bot/conversation_delivery.py` 清洗消息段，走幂等发件箱并记录 OneBot 回执。
  `bot/self_model.py` 统一写入认知账本，SQL 结构放在 `bot/cognition_schema.py`。
- Web 面板的模型、文风、工具、贴图与群聊标注训练路由分别有注册入口（含 `website/ceylan_dashboard_group_thread.py`）。静态文本资产与动态接口支持 ETag 协商与按需 gzip 传输，路由继续使用原有路径和 Flask 管理员会话。

## 证据读写与召回预算

[memory_runtime.py](../bot/memory_runtime.py) 从当前文本、说话人与当轮会话焦点建立查询。召回读模型先按会话范围、证据有效性和查询时间过滤，再用词项相关性筛候选，调用融合排序和一跳解析。每条入选材料保留来源及知识类型，装配时按整块扣除字符预算。读取失败记录为降级，冲突由证据解析器标注。

群聊按目标消息冻结最近 30 条。实时窗口内已有的证据以及目标之后的原始消息不参加
该轮历史召回。群聊、QQ 私聊和网页直聊共用 RippleMem。显式回忆与自我查询共用一次
检索结果。一跳关联保留逐命题的人物来源。同一发言人的旧原话也可按同一会话与共同
话题关联，两条原话各有独立事件 ID。最终清单
按通道记录检索状态，只在关联两端的材料都进入请求时标为已使用。向量边和二跳扩展
仍按 R08 人工评审流程验证。

| 本轮请求 | 候选上限 | 初召回条数 | 一跳扩展上限 | 记忆装配字符上限 |
|---|---:|---:|---:|---:|
| 最多 24 字的非显式回忆 | 48 | 2 | 1 | 900 |
| 其他普通对话 | 80 | 4 | 2 | 2000 |
| 显式回忆 | 160 | 8 | 4 | 2400 |

表中是 `recall_for_turn()` 的默认配额。最终提示词中的数量取决于会话范围、实际匹配、冲突处理和可用字符。世界知识检索另有搜索限额并参与最终字符预算。[召回编排](../bot/memory_runtime.py) · [证据渲染](../bot/ripple_evidence.py) · [预算装配](../bot/memory_manifest.py)

## 确认、情绪与后台循环

- **QQ 回复证据**。发件箱将证据和待发内容用于生成投递键，每个气泡单独领取和记录。渠道同步确认、明确失败、结果不确定分别记为 `accepted`、`failed`、`unknown`。渠道确认记录的是接口接受结果，接收方实际看见需单独验收。[投递逻辑](../bot/conversation_delivery.py)
- **实时情绪**。情绪状态向各自基线指数回归，分人态度将长期关系和带时间衰减的近期互动结合。对话侧接收语气和关系措辞线索。运行态由授权文件决定，授权模式包括 `direct` 和 `reviewed`。面板用独立状态字段展示当前授权和影子内核。[情绪引擎](../bot/affect_engine.py) · [授权解析](../bot/expression_gate.py)
- **主动话题**。空闲任务确认时段和会话近况，选取来源清楚且尚未用过的素材，再检查与已发话题的重复程度。生活线候选按记录类别限定鲜度。工具查询和送达事件可进入认知闭环，供下一轮状态更新。[生活线候选](../bot/life_line.py) · [话题入口](../bot/qq_bridge/autonomy.py) · [认知闭环](../bot/cognition_runtime.py)

## 控制平面

```mermaid
sequenceDiagram
  participant B as Bot host
  participant W as Web console
  participant A as Admin
  B->>W: HTTPS heartbeat / telemetry
  A->>W: Edit settings
  B->>W: Outbound sync poll
  W-->>B: Pending command (carried in the sync response)
  B->>B: Validate and apply
  B->>W: Acknowledgement
```

网站不主动访问机器人主机，适合两台不同云服务器。基础心跳与详细遥测独立，详细监控失败不会中断聊天。

## 命令的鉴权与完整性（实测口径）

控制面**没有**对请求体做 HMAC/RSA 签名。实际依赖三层：

1. 传输鉴权：一把共享随机令牌 `CEYLAN_BOT_TOKEN`，服务端用 `hmac.compare_digest` 做常量时间比较（只当比较器，不参与签名计算），要求长度 ≥ 32。
2. 命令契约：`ceylan_control_core.validate()` 只有 `settings` / `memory_set` / `cache_clear` / `cache_edit` 四个动词，数值型参数按 `RANGES`/`FLOATS`/`BOOLS` 严格校验类型与区间。网站入队前校验一次，机器人生效前再校验一次；不存在可执行 shell、任意路径或 Python 的命令面。
3. 乐观并发与防重放：`revision = sha256(sort_keys=True, separators=(',',':'))` 的三层比较（网站、apply、process）；命令 id 为 32 位十六进制并记入台账去重；过期时间要求落在 `(now, now+660]` 区间，过期时间过远的命令同样拒绝。

唯一真正的密码学绑定在密钥通道：机器人本地生成 RSA-4096，其 SPKI 公钥随 keys sync 上传，浏览器用 RSA-OAEP(SHA-256) 加密新 Key，OAEP label 固定为 `id:action:target:revision`，密文长度必须恰好 512 字节。因此一段密文与某一条命令一一绑定，既不能被挪用到别的命令，伪造的命令也带不出合法密文。明文密钥从不上行。

## 同机部署的文件桥

同机部署可使用共享文件桥。网站从 `data/control-v4/state.json` 读取状态，将命令 JSON 写进 `data/control-v4/inbox/`，由机器人的事件循环消费。`launcher.py` 负责把两端的 `CEYLAN_*` 路径对齐到同一个 `DATA_DIR`。

## 目录

- `bot/`：机器人、心跳、遥测、控制同步、密钥管理与互动功能。
- `website/`：可选 Flask 参考应用及增量模块。
- `deploy/`：备份优先安装器。
- `examples/`：不含秘密的配置模板。
- `tests/`：发布隐私与配置行为测试。
