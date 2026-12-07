# 更新日志

## v4.4.0 — 全量记忆库统一 SQLite 架构与持久化倒排检索升级

### 核心升级

- **统一 WAL SQLite 记忆引擎（`bot/memory_sqlite.py` → `DATA_DIR/memory/memory.db`）**：
  - 将群长期事实（`group_facts` / `group_fact_tokens`）、世界知识库（`world_knowledge` / `world_knowledge_tokens`）、群友档案（`member_profiles`）、自定义记忆（`custom_memory`）、看图笔记（`vision_notes` / `vision_note_tokens`）、设定世界书索引（`worldbook_meta` / `worldbook_entries` / `worldbook_tokens`）、会话流水与私聊/群聊会话快照（`history_turns` / `session_histories` / `private_memories`）统一收敛至高性能 WAL 模式 SQLite。
  - **无损自动增量迁移**：通过 `legacy_sync` 记录 `(mtime_ns, size)`，检测到旧版 JSON/JSONL 首次存在或被外部修改时自动导入 `memory.db`；原始旧文件保留不删，损坏 JSON 继续保留 `.corrupt*` 副本。
  - **严格只读 X15 保证**：`ro_session()` 与 `ro_*` 查询路径使用 `?mode=ro` + `PRAGMA query_only=ON`，在空目录或冷库下绝不建目录、建库或产出 `-wal`/`-shm` 旁路文件。
- **认知与人格 SQLite 倒排检索精准化（`cognition.db` & `persona.db`）**：
  - `bot/cognition_schema.py` 与 `bot/self_model.py` 新增 `event_tokens`、`belief_tokens` 持久化倒排索引及 `token_index_v1` 自动回填，以 `hits DESC, idf_score DESC, ts DESC` 排序替代纯时间倒序 `LIKE` 截断，高噪声干扰下多词旧记忆 `Recall@3` 由 `0%` 提升至 `100%`；同时缓存 `_SCHEMA_READY` 跳过重复 DDL。
  - `bot/persona_store.py` 新增 `memory_tokens` 倒排索引与 SQLite IDF 查询，消除冷启动整表进内存建索引延迟。
- **后台面板、备份与全量校验**：
  - 接入 `website/ceylan_dashboard_memory.py`（SQL 索引分页查询）与 `website/ceylan_dashboard.py`（自定义记忆与会话列表/详情读取）；`deploy/ha/sync_backup.py` `stage_snapshot()` 自动以 `sqlite3.backup()` 安全备份 `data/memory/memory.db`。
  - 新增 `tests/test_memory_sqlite.py` 专项契约测试，全量回归 239/239 测试套件通过。

## v4.3.0 — Sanctum 新版控制台、五分钟零基础安装包与 NapCat 引导升级

### 安装体验与快速脚本升级（Win + Linux）

- **Sanctum UI 视觉一致性**：全面改版浏览器安装向导（`deploy/visual_installer.html`、`deploy/topology_form.html`、`deploy/connection_form.html`）与控制台内嵌向导页（`website/setup_wizard.py` `/setup`、`/admin/connections`），沿用 Laterano VI Sanctum 风格并支持 `daylight` / `abyss` 明暗主题同步。
- **零基础五分钟开聊向导**：
  - 初始拓扑默认提供 **「本机电脑运行」**（Windows 默认）与 **「一台云服务器运行」**（Linux 默认），将两机热备 / 三节点仲裁收敛进「进阶自定义」，控制台 `DeploymentPage` 同步改为单台/本机优先并支持按需切换生成对应 systemd 模板。
  - 模型预设新增 **DeepSeek / 阿里云百炼通义 / 硅基流动 / Moonshot / 本机 Ollama / 自定义** 一键模板，DeepSeek 默认填入可用的 `deepseek-chat`，并支持一键生成及复制管理员账号密码。
- **NapCat / OneBot v11 从零手把手引导**：
  - `deploy/connection_form.html` 内置连接原理图、Windows NapCat.Shell 图文步骤、Linux Docker 一键拉起按钮（`POST /api/napcat-docker`，不重建或重启已存在的 `napcat` 容器）、Lagrange/LLOneBot 通用说明、`onebot11.json` 模板生成器与 4 项常见排错清单。
  - 后端 `deploy/setup_connections.py` 扩展本机安全候选发现目录（`data/napcat/config`、常见桌面/安装目录及 3001/3000/6700/8080 回环探测）并按连接拒绝/401-403/超时/握手异常输出具体新手排查建议。
- **Win + Linux 安装与启动器优化**：
  - `deploy/windows_quickstart.cs` 新增 Sanctum 进度启动窗、保留 `config.env`/`data/`/`logs/`/`memory/`/`personas/` 的**安全原地升级**、开始菜单快捷方式及启动就绪检测。
  - `install-windows.cmd` 增加 `runtime/` 与 `venv/` 优先检测及 `winget` 一键安装 Python 引导；`start.bat` 支持无 `config.env` 时自动跳转向导、动态读取 `WEB_PORT`、完成启动校验并自动打开 Sanctum 控制台；`install-linux.sh` 支持跨版本 Python 检测、`venv/ensurepip` 缺失提示以及无桌面/SSH 环境自动附加 `--no-browser` 并打印可复制的 SSH 隧道命令。
- **Sanctum 前端性能与安全脱敏**：合入响应式 WebP 资产与按路由代码分割（`website/static/sanctum/`），清理控制台与前端预览中的固定生产 IP 与示例地域，完善 `QUICKSTART.md`、`docs/VISUAL_INSTALL.md`、`docs/DEPLOYMENT.md` 与 `README.md`。

## 2026-12-05 — 模块化桥接、听弦重排、群聊话题训练台与全周期性能优化

### 新增与完善

- **QQ 桥接模块化拆分**：将原单体桥接按职责拆分为 `bot/qq_bridge/` 子模块（入站、生成、投递、记忆、工具、维护等），并保留 `bot/qq_openclaw_bridge.py` 兼容外观入口与 `bot/message_relay.py`、`bot/drawing_workflow.py`、`bot/reply_recovery.py` 等独立模块。
- **听弦候选重排与便携文风索引**：新增 `bot/tingxian/` 与 `tingxian-assets/dialogue-zh.f32.gz`，实现纯标准库文风打分、截断 JSON 候选安全抽取与多维证据过滤。
- **群聊人物话题识别与人工标注训练台**：新增 `bot/group_thread.py`、`bot/group_thread_store.py` 与控制台「标注训练」接口（`website/ceylan_dashboard_group_thread.py`），支持轨迹留存、在线试跑、标注评测与热更新词典；`bot/self_query.py` 与群聊解析同步去除硬编码角色称呼。
- **全周期性能优化**：
  - `group_thread_store` 轨迹记录改用 O(1) 追加写与周期性截断压缩，`evaluate_annotations()` 复用单次投影状态并加入 mtime 缓存；`group_thread` 补齐文件存在/变更键缓存校验并预编译热路径正则。
  - `tingxian` 预切片文风矩阵并缓存特征与 prompt 向量；`memory_runtime` 复用时区与正则对象；`qq_bridge/generation.py` 避免热循环重复加载词典。
  - Web 控制台与 PWA 增加静态文本资产内存 gzip + ETag `304` 协商、动态响应按需 gzip 压缩、SQLite WAL + 初始化缓存，以及隐藏标签页轮询暂停。
- **文档与仓库一致性**：修复文档失效链接与旧路径引用，同步 `README.md`、`docs/ARCHITECTURE.md`、`docs/CONFIGURATION.md`、`.env.example` 与 `.gitignore`，清理临时文件并隔离本地测试产物。

## v4.2.0

- 发布独立的 Moonbridge QQ 原生适配器。平台内置同一份源码。补充私密动态工作流、登录态探针、退避恢复和配置离线检查。
- 新增 Windows x64 自包含快速开始 EXE。保留跨平台脚本部署包，向导支持测试模型 API 及导入已准备的原生 QQ 配置。
- 新增 DeepSeek Harness 组合包，提供本机后台探测和控制台、网页私聊入口。

## 2026-12-01 — 活人感闭环、Stage 3 口径统一与安全/HA 加固

### 新增与完善

- **全量认知与情感闭环上线**：新增 `bot/cognition_runtime.py`，在保持纯函数内核契约（M07/M08/L01–L03/G02–G04）零 I/O 隔离的前提下接通实时对话承诺/目标捕获、情景化整理、生活线香港实时片段、分人情绪态度记忆与群聊情绪加速接话。
- **Stage 3 口径统一**：明确区分底层影子内核（`emotion_shadow` / 离线回放与 preflight 恒为 `expression_control=False`）与线上人工签字实时语气接管（`expression_gate` / `ops/expression_authorization.json` `mode=direct`，`live_expression_active` / `stage3_scope`）。
- **HA 防脑裂与防重放加固**：HMAC 载荷加入随机 `nonce` 与 `sender` 绑定、HTTPS 探活收紧至 `200..399`、`_hk_alive` 严格要求 `qqbot_active`、`node_agent` 持久化单调 fencing epoch、`/v1/failback` 与 `qingyi_ops.py` 强制校验 US 停机后才切回主权、`parse_bool("false")` 修正、发布脚本纳入 `deploy/ha` 与失败自动回滚。
- **直连 PWA 崩溃恢复与 Web 安全/并发加固**：`direct_chat` 新增 `in_flight` 超时自动重入队恢复；`real_ip()` 仅信任受控代理；`/api/visitor-location` 增加会话持有列表 + HMAC `visit_token` + IP 绑定校验；`models.json`、`persona_policy.json` 与 `custom_memory.json` 全量改用文件事务锁 + `0600` 原子写入；`launcher.py` 持久化随机 Session 密钥并在沿用默认密码时显式告警；巡检轮次锁按持有者身份隔离 90 秒续期宽限；修复 `group_memory_store.build_context(..., budget=0)`。

## Unreleased — 2026-09-19

### 新增

- 可选 Flask Web 控制台：基础心跳、详细遥测、服务链路、主机资源和事件视图。
- 群长期记忆查看、编辑、清空和重建；回复、巡群与记忆参数可管理。
- 视觉与 OpenClaw 模型密钥的测试、替换、回滚和操作结果确认。
- 私有跨设备粘贴板，支持过期清理和乐观并发冲突保护。
- 互动实验室：健康分、状态、七日活跃、群排行、成就、模式、安静时段、巡群预算和本地彩蛋。
- 出站式心跳和控制同步；控制台无需主动连接机器人主机。
- 备份优先安装器、环境变量示例、systemd 示例和 GitHub Actions 测试。

### 改进

- 机器人名、人物名、人物设定、触发词、网站名、节点名、域名和路径全部可配置。
- 默认短回复策略支持一到两句一条、连续两到三条，减少长篇输出和 Token 消耗。
- 增加模型并发、队列长度、去重、会话锁、后台任务上限和断线恢复。
- 图片上下文、视觉消息格式、群记忆压缩和巡群策略增强。

### 安全与隐私

- 群黑名单不再包含任何仓库默认 ID。
- 黑名单群不回复、不缓存、不巡群、不写记忆、不统计，并从 NapCat 群列表和遥测中过滤。
- 遥测只报告黑名单功能是否启用及数量，不上传具体 ID。
- 移除公开源码中的固定生产域名、服务器地址、QQ 账号和群号。

### 兼容性

- 根目录入口保留为兼容启动器。
- 旧 `CEYLAN_*` 环境变量名继续支持，但显示品牌不再写死。

## 早期版本

- 初始版本提供 NapCat OneBot WebSocket 到 OpenClaw 的 QQ 群机器人桥接、基础图片理解、任务模式和群聊上下文。
