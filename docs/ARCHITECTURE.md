# 架构与数据流

## 运行平面

NapCat 通过 OneBot 11 WebSocket 把事件交给 Bridge。Bridge 在入口完成去重、发送者忽略和群黑名单判断，再决定写入上下文、调用视觉模型或 OpenClaw、以及回复 QQ。

群长期记忆只保存压缩摘要；短期缓存和巡群状态分别落盘。黑名单过滤在入口、装饰器、状态读写和遥测四处重复执行，避免单点遗漏。

## 对话与投递

`launcher.py` 持有进程级单实例锁，负责一起启动和回收 Bot 与 Web。NapCat
接入、入站去重和并发上限由 `bot/ceylan_runtime.py` 管理。Bridge 保留 QQ 协议、
会话分流和现有配置入口。

- 私聊由 `bot/private_inbox.py` 合并短时间内的片段，并按会话顺序处理。
- `bot/reply_prompt.py` 组装稳定身份、当前场景、证据和最终消息。
  `bot/reply_review.py` 处理归属、复读及亲历来源检查。
- Dialogue V2 / Reply V3 的复核与改稿在后处理共享预算内只调用一次模型（`reply_postprocess.py`），并在短聊首条预算耗尽后回退本地规则。
  `bot/history_log.py` 增量维护近期会话索引，并在流水轮转或被其他进程更新时重建。
- PWA 直连（`direct_chat.py`）保留持久化 `in_flight` 队列，Worker 异常退出后超时自动重入队（上限 2 次）或标错，不丢消息也不永久卡在 `processing`；直连与 QQ 主人私聊共享 `private-user-<master_uid>` 连续记忆。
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
- Web 面板的模型、文风、工具和贴图路由分别有注册入口。路由继续使用原有路径和
  Flask 管理员会话。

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

当机器人与网站在同一台主机（本项目现状）时，HTTP 往返被整体绕过：网站直接读 `data/control-v4/state.json`，并把命令 JSON 写进 `data/control-v4/inbox/`，由机器人的事件循环消费。`launcher.py` 负责把两端的 `CEYLAN_*` 路径对齐到同一个 `DATA_DIR`。

## 目录

- `bot/`：机器人、心跳、遥测、控制同步、密钥管理与互动功能。
- `website/`：可选 Flask 参考应用及增量模块。
- `deploy/`：备份优先安装器。
- `examples/`：不含秘密的配置模板。
- `tests/`：发布隐私与配置行为测试。
