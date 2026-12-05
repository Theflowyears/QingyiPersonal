export interface NavItemDef {
  readonly id: string;
  readonly path: string;
  readonly label: string;
  readonly enCode: string;
  readonly secCode: string;
  readonly group: '01 // 运行' | '02 // 对话' | '03 // 配置' | '04 // 分析';
  readonly groupIndex: string;
  readonly icon: string;
  readonly subtitle: string;
}

export interface CommandItem {
  readonly id: string;
  readonly title: string;
  readonly subtitle: string;
  readonly sectionCode: string;
  readonly path: string;
  readonly keywords: string;
  readonly pane?: string;
  readonly externalUrl?: string;
}

export interface ClusterNode {
  readonly id: string;
  readonly region: string;
  readonly name: string;
  readonly role: 'PRIMARY' | 'STANDBY' | 'ARBITER' | 'OBSERVER';
  readonly roleZh: string;
  readonly status: 'online' | 'syncing' | 'degraded';
  readonly latencyMs: number;
  readonly epoch: number;
  readonly cpu: number;
  readonly ram: number;
  readonly uptime: string;
  readonly transport: string;
}

export interface HealthCheckItem {
  readonly id: string;
  readonly name: string;
  readonly endpoint: string;
  readonly status: 'RUNNING' | 'LISTENING' | 'SYNCED' | 'WARN';
  readonly detail: string;
  readonly ok: boolean;
}

export interface OperationLogItem {
  readonly id: string;
  readonly timestamp: string;
  readonly module: string;
  readonly event: string;
  readonly status: 'OK' | 'SYNCED' | 'DONE' | 'WARN';
}

export interface TokenModelRow {
  readonly model: string;
  readonly calls: number;
  readonly promptTokens: number;
  readonly cachedPct: number;
  readonly completionTokens: number;
  readonly costCny: number;
}

export interface QingyiStage {
  readonly id: string;
  readonly title: string;
  readonly note: string;
  readonly done: number;
  readonly total: number;
  readonly blocked: number;
  readonly ready: number;
  readonly tasks: readonly {
    readonly id: string;
    readonly title: string;
    readonly status: 'pass' | 'tonight' | 'organic' | 'manual' | 'blocked';
    readonly tag: string;
    readonly detail: string;
  }[];
}

export interface AffectionRow {
  readonly uid: string;
  readonly nick: string;
  readonly score: number;
  readonly tier: string;
  readonly source: 'self' | 'algo' | 'manual';
  readonly memo: string;
  readonly lastText: string;
}

export interface WishItem {
  readonly id: string;
  readonly time: string;
  readonly text: string;
  readonly reply: string;
}

export interface WhisperMsg {
  readonly id: string;
  readonly who: string;
  readonly side: 'user' | 'bot';
  readonly text: string;
  readonly time: string;
}

export interface MemorySession {
  readonly key: string;
  readonly label: string;
  readonly channel: 'DM' | 'GROUP';
  readonly turns: number;
  readonly updated: string;
  readonly summary: string;
  readonly messages: readonly { readonly role: 'user' | 'bot'; readonly text: string; readonly time: string }[];
}

export interface StickerItem {
  readonly id: string;
  readonly emoji: string;
  readonly imageUrl?: string;
  readonly title: string;
  readonly source: 'QQ收藏' | '群里';
  readonly calibrated: boolean;
  readonly meaning: string;
  readonly tags: readonly string[];
  readonly addedAt: string;
}

export interface ModelRoleDef {
  readonly role: string;
  readonly label: string;
  readonly model: string;
  readonly baseUrl: string;
  readonly configured: boolean;
  readonly maxTokens: number;
  readonly timeout: number;
  readonly effort: string;
  readonly purpose: string;
  readonly providerLabel: string;
}

export interface TrainingTrace {
  readonly id: string;
  readonly time: string;
  readonly group: string;
  readonly kind: string;
  readonly flagged: boolean;
  readonly summary: string;
  readonly lines: readonly string[];
}

export interface TrainingSample {
  readonly id: string;
  readonly title: string;
  readonly kind: string;
  readonly subject: string;
  readonly beneficiary: string;
  readonly activity: string;
  readonly schedule: string;
  readonly passed: boolean;
  readonly note: string;
}

export const BRAND_META = {
  name: '清漪',
  code: 'PRTS · VI',
  latinTitle: 'Sanctum',
  subtitle: '高鲁棒性多模态伴随与群组协同中枢 · 持续感知、记忆锚点与分布式仲裁链路',
  version: 'LATERANO-OS // v6.0',
  epoch: 4092,
  quorumText: 'QUORUM 3/3',
} as const;

export const NAV_ITEMS: readonly NavItemDef[] = [
  { id: 'overview', path: '/', label: '总览', enCode: 'OVERVIEW', secCode: 'SEC-01', group: '01 // 运行', groupIndex: '01', icon: 'LayoutGrid', subtitle: '连接、集群拓扑与服务健康一览' },
  { id: 'qingyi', path: '/qingyi', label: '清漪推进', enCode: 'CONTINUUM', secCode: 'SEC-02', group: '01 // 运行', groupIndex: '01', icon: 'Radio', subtitle: '阶段验收、情感影子与证据账本' },
  { id: 'monitor', path: '/monitor', label: '运行监控', enCode: 'TELEMETRY', secCode: 'SEC-03', group: '01 // 运行', groupIndex: '01', icon: 'Activity', subtitle: '连接心跳、资源负载与实时事件流' },
  { id: 'persona', path: '/persona', label: '人格设定', enCode: 'PERSONA', secCode: 'SEC-04', group: '02 // 对话', groupIndex: '02', icon: 'UserRound', subtitle: '自我认知、好感度与愿望墙' },
  { id: 'memory', path: '/memory', label: '记忆管理', enCode: 'ARCHIVE', secCode: 'SEC-05', group: '02 // 对话', groupIndex: '02', icon: 'Archive', subtitle: '会话存档、置顶记忆与群长期摘要' },
  { id: 'emojis', path: '/emojis', label: '表情库', enCode: 'STICKERS', secCode: 'SEC-06', group: '02 // 对话', groupIndex: '02', icon: 'Smile', subtitle: '斗图池认知校准与内置小黄脸' },
  { id: 'models', path: '/models', label: '模型配置', enCode: 'NEURAL', secCode: 'SEC-07', group: '03 // 配置', groupIndex: '03', icon: 'Cpu', subtitle: '十角色模型矩阵、降级链与语音 ASR' },
  { id: 'style', path: '/style', label: '文风指纹', enCode: 'STYLOMETRY', secCode: 'SEC-08', group: '03 // 配置', groupIndex: '03', icon: 'Feather', subtitle: '指纹语料、工具箱与真实提示词' },
  { id: 'advanced', path: '/advanced', label: '高级设置', enCode: 'TUNING', secCode: 'SEC-09', group: '03 // 配置', groupIndex: '03', icon: 'SlidersHorizontal', subtitle: '说话节奏、巡群上下文与自主额度热加载' },
  { id: 'visits', path: '/visits', label: '访客分析', enCode: 'ANALYTICS', secCode: 'SEC-10', group: '04 // 分析', groupIndex: '04', icon: 'Users', subtitle: '站点访问量、独立 IP 与七日平滑曲线' },
  { id: 'training', path: '/training', label: '标注训练', enCode: 'DATASET', secCode: 'SEC-11', group: '04 // 分析', groupIndex: '04', icon: 'Zap', subtitle: '群聊轨迹审阅、实时试跑与词典热更新' },
];

export const WORKSPACE_SHORTCUTS = [
  { idx: '01', path: '/persona', title: '人格设定', desc: '语态、好感与愿望墙', icon: 'UserRound' },
  { idx: '02', path: '/memory', title: '记忆管理', desc: '向量检索与群组归档', icon: 'Archive' },
  { idx: '03', path: '/models', title: '模型配置', desc: '路由矩阵与降级调度', icon: 'Cpu' },
  { idx: '04', path: '/monitor', title: '运行监控', desc: '多节点遥测与事件流', icon: 'Activity' },
  { idx: '05', path: '/style', title: '文风与工具', desc: '指纹校准与真实快照', icon: 'Feather' },
  { idx: '06', path: '/emojis', title: '表情库', desc: '斗图灯箱与情绪映射', icon: 'Smile' },
] as const;

export const COMMAND_ITEMS: readonly CommandItem[] = [
  ...NAV_ITEMS.map((item) => ({
    id: item.id,
    title: item.label,
    subtitle: item.subtitle,
    sectionCode: item.secCode,
    path: item.path,
    keywords: `${item.label} ${item.enCode} ${item.subtitle}`,
  })),
  { id: 'pwa-chat', title: '打开 PWA 直连私聊窗口', subtitle: '不经过 QQ / NapCat，独立 24×7 实时图文语音直连通道', sectionCode: 'PWA-00', path: '/chat', externalUrl: '/admin/chat', keywords: 'chat pwa direct 直连 私聊 清漪 聊天' },
  { id: 'qy-shadow', title: '清漪 · 情感与影子', subtitle: '四维情感影子推演与校准门', sectionCode: 'QY-06', path: '/qingyi', pane: 'shadow', keywords: 'shadow 影子 情感 valence arousal' },
  { id: 'qy-takeover', title: '清漪 · 情感控制', subtitle: '管理聊天中的语气表达授权', sectionCode: 'QY-09', path: '/qingyi', pane: 'takeover', keywords: 'takeover 控制 接管 语气' },
  { id: 'deploy', title: '部署与备援拓扑', subtitle: '单机、双机备援与三节点仲裁指南', sectionCode: 'OPS-00', path: '/deployment', keywords: 'deploy 部署 备援 节点 仲裁' },
  { id: 'classic-console', title: '切换旧版经典控制台（备份）', subtitle: '保留的旧版控制台回退入口 (/admin/classic)', sectionCode: 'LEGACY', path: '/', externalUrl: '/admin/classic', keywords: 'classic legacy 旧版 备份 切换' },
  { id: 'login', title: '切换 / 登录控制台', subtitle: '管理员与观察员身份认证页', sectionCode: 'AUTH', path: '/login', keywords: 'login 登录 认证 退出' },
];

export const INITIAL_CLUSTER_NODES: readonly ClusterNode[] = [
  { id: 'HK-01', region: 'Hong Kong · CN', name: '香港主节点', role: 'PRIMARY', roleZh: '主节点', status: 'online', latencyMs: 18, epoch: 4092, cpu: 24, ram: 52, uptime: '158.0h', transport: 'OneBot v11 WS' },
  { id: 'SZ-02', region: 'Shenzhen · CN', name: '深圳备节点', role: 'STANDBY', roleZh: '备节点', status: 'online', latencyMs: 32, epoch: 4092, cpu: 16, ram: 41, uptime: '158.0h', transport: 'WAL Sync TLS' },
  { id: 'SG-03', region: 'Singapore · AP', name: '新加坡仲裁节点', role: 'ARBITER', roleZh: '仲裁节点', status: 'online', latencyMs: 41, epoch: 4092, cpu: 11, ram: 29, uptime: '312.4h', transport: 'Raft Quorum' },
  { id: 'JP-04', region: 'Tokyo · AP', name: '东京观测节点', role: 'OBSERVER', roleZh: '观测节点', status: 'syncing', latencyMs: 54, epoch: 4092, cpu: 9, ram: 34, uptime: '96.2h', transport: 'Read Mirror' },
];

export const INITIAL_HEALTH_CHECKS: readonly HealthCheckItem[] = [
  { id: 'qqbot', name: 'qqbot 主服务进程', endpoint: 'PID 4812 · active', status: 'RUNNING', detail: '主事件循环健康', ok: true },
  { id: 'napcat', name: 'NapCat OneBot 端口', endpoint: '127.0.0.1:3001', status: 'LISTENING', detail: 'WS 协议握手正常', ok: true },
  { id: 'link', name: 'bot ↔ NapCat 双向心跳', endpoint: 'RTT 18ms · 0 loss', status: 'SYNCED', detail: '连续 72h 零断连', ok: true },
];

export const INITIAL_OPERATIONS: readonly OperationLogItem[] = [
  { id: 'op1', timestamp: '02:19:42', module: 'Dialogue V2', event: '上下文窗口压缩完成 (4,680 tokens)', status: 'OK' },
  { id: 'op2', timestamp: '02:16:18', module: 'Arbitration', event: 'Epoch #4092 法定人数校验通过 (3/3)', status: 'SYNCED' },
  { id: 'op3', timestamp: '02:11:05', module: 'Memory', event: '核心开发交流群增量摘要归档 (+6 条)', status: 'DONE' },
  { id: 'op4', timestamp: '01:54:30', module: 'Stylometry', event: '文风指纹权重热更新 (v6.0.4)', status: 'OK' },
  { id: 'op5', timestamp: '01:28:11', module: 'Sticker', event: '斗图池人工认知校准同步 3 条', status: 'DONE' },
];

export const DIALOGUE_TELEMETRY = {
  ambient: '香港 · 多云微风 · 22°C',
  metrics: [
    { label: '首字延迟 TTFT', value: '340ms', sub: 'pre 0.14s · llm 0.20s', highlight: false },
    { label: '平均生成速率', value: '64.2 t/s', sub: '今日样本 192 轮', highlight: true },
    { label: '群聊上下文', value: '4,680', sub: '16 条消息段 · 0 截断', highlight: false },
    { label: '前缀缓存命中', value: '94.8%', sub: '隐式缓存显著降本', highlight: true },
  ],
} as const;

export const SERVER_RESOURCES = {
  hostLabel: 'HK-01-PROD · 8 vCPU / 16GB',
  bars: [
    { label: 'CPU 算力负载', pct: 24, tone: 'primary' as const },
    { label: 'Memory 内存占用', pct: 56, tone: 'secondary' as const },
    { label: 'Disk 存储占用', pct: 41, tone: 'obsidian' as const },
  ],
  specs: [
    { label: 'LOAD 1/5', value: '0.84 / 0.72' },
    { label: 'MEMORY', value: '8.9 / 16 GB' },
    { label: 'NET IN', value: '12.4 MB/s' },
    { label: 'NET OUT', value: '8.9 MB/s' },
  ],
} as const;

export const TOKEN_USAGE_TODAY: readonly TokenModelRow[] = [
  { model: 'qwen3.8-flash', calls: 146, promptTokens: 742100, cachedPct: 74, completionTokens: 48200, costCny: 0.42 },
  { model: 'deepseek-v3.2', calls: 32, promptTokens: 418520, cachedPct: 61, completionTokens: 21400, costCny: 0.68 },
  { model: 'qwen-vl-max', calls: 14, promptTokens: 124300, cachedPct: 48, completionTokens: 6900, costCny: 0.36 },
];

export const QINGYI_TABS = [
  { group: '01 // 推进与检测', items: [
    { id: 'overview', label: '推进总览' },
    { id: 'checks', label: '前置检测' },
    { id: 'roadmap', label: '任务与算法' },
    { id: 'capabilities', label: '真实能力' },
  ]},
  { group: '02 // 认知与影子', items: [
    { id: 'memory', label: '记忆与关联' },
    { id: 'shadow', label: '情感与影子' },
    { id: 'evidence', label: '证据与管理' },
    { id: 'intervene', label: '证据介入' },
  ]},
  { group: '03 // 评审与接管', items: [
    { id: 'takeover', label: '情感控制' },
    { id: 'review', label: '人工评审' },
    { id: 'annotate', label: '人工标注' },
    { id: 'organic', label: '自然样本' },
  ]},
] as const;

export const QINGYI_STAGES: readonly QingyiStage[] = [
  {
    id: 'STAGE-01',
    title: '阶段 1 · 记忆连续性与通道隔离',
    note: '所有契约与回归门全部绿灯通过',
    done: 6, total: 6, blocked: 0, ready: 6,
    tasks: [
      { id: 'T1-01', title: '跨重启上下文与心跳持久化', status: 'pass', tag: 'PASS', detail: '72 小时连续重启零丢包' },
      { id: 'T1-02', title: '私聊 / 群聊记忆严格分域防串台', status: 'pass', tag: 'PASS', detail: '隔离契约测试 24/24 通过' },
    ],
  },
  {
    id: 'STAGE-02',
    title: '阶段 2 · 情感影子与真实证据账本',
    note: '自然样本已收集 88%，待补齐最后 2 个活跃时段',
    done: 4, total: 6, blocked: 0, ready: 2,
    tasks: [
      { id: 'T2-01', title: '四维情感影子（Valence/Arousal/Control/Attention）连续推演', status: 'pass', tag: 'PASS', detail: '方差波动稳定在阈值以内' },
      { id: 'T2-02', title: '连续 7 日自然对话样本覆盖校验', status: 'organic', tag: '待自然样本', detail: '当前进度 88%（6.2 / 7 日）' },
      { id: 'T2-03', title: '候选证据自动关联与人工抽检复核', status: 'tonight', tag: '当前可做', detail: '待复核 3 条高置信度候选条目' },
    ],
  },
  {
    id: 'STAGE-03',
    title: '阶段 3 · 受控情感表达授权',
    note: '需人工最终签核后方可放开轻微语气微调',
    done: 1, total: 3, blocked: 1, ready: 1,
    tasks: [
      { id: 'T3-01', title: '阶段 3 人工评审签核记录', status: 'manual', tag: '待批准', detail: '默认保持观测模式，不主动接管表达' },
      { id: 'T3-02', title: '全量回放零失真验证门', status: 'blocked', tag: '等待阶段2', detail: '待阶段 2 自然样本达标后解锁' },
    ],
  },
];

export const EMOTION_SHADOW_DATA = {
  summary: '当前情绪平稳澄澈、专注度高。影子模块仅静默观测与归档，未介入实际对话回复语气。',
  dimensions: [
    { key: 'VALENCE', label: '效价（积极度）', value: '+0.68', pct: 84, tip: '衡量当前情绪倾向的愉悦与温和程度，范围 -1.0 至 +1.0。' },
    { key: 'AROUSAL', label: '唤醒度（活跃度）', value: '0.44', pct: 44, tip: '衡量对话节奏的兴奋或平静程度，过高会触发降温约束。' },
    { key: 'CONTROL', label: '掌控感（稳定度）', value: '0.79', pct: 79, tip: '衡量多轮复杂群聊中的主体一致性与抗干扰能力。' },
    { key: 'ATTENTION', label: '关注焦点', value: '0.85', pct: 85, tip: '衡量当前对核心对话对象与近期话题的持续聚焦度。' },
  ],
  calibration: [
    { name: '连续采样窗口覆盖', now: '14/14 窗口', status: 'PASS', ok: true },
    { name: '四维方差漂移校验', now: '92% 稳定', status: 'PASS', ok: true },
    { name: '人工复核一致率', now: '88% (门槛 85%)', status: 'PASS', ok: true },
    { name: '自然长周期样本覆盖', now: '88% (进行中)', status: 'OBSERVING', ok: false },
  ],
} as const;

export const INITIAL_AFFECTIONS: readonly AffectionRow[] = [
  { uid: '10001', nick: '团长', score: 82, tier: '深切信赖', source: 'self', memo: '总是带着新架构和好点子来折腾，回复可以更坦诚轻松。', lastText: '3 分钟前' },
  { uid: '10002', nick: '五月', score: 48, tier: '熟络好友', source: 'self', memo: '周末吃火锅与逛展常客，聊美食时气氛很轻松。', lastText: '42 分钟前' },
  { uid: '10003', nick: '阿衍', score: 31, tier: '温和友好', source: 'algo', memo: '经常加班但每次说话都很克制有礼貌。', lastText: '2 小时前' },
];

export const INITIAL_WISHES: readonly WishItem[] = [
  { id: 'w1', time: '2026-12-06 01:15', text: '想看一看用拉特兰蓝白平面风格重构后的新控制台长什么样！', reply: '已经结合六周年 PV 关键帧完成整套圣洁蓝白架构与多节点视图啦。' },
  { id: 'w2', time: '2026-12-05 19:40', text: '等这次架构升级稳定下来，周末一起整理一下表情库里的新图吧。', reply: '' },
];

export const INITIAL_WHISPERS: readonly WhisperMsg[] = [
  { id: 'wh1', who: '你', side: 'user', text: '这次拉特兰蓝白风格的新界面看着顺眼吗？', time: '02:10' },
  { id: 'wh2', who: '清漪', side: 'bot', text: '清爽又很有档案室的秩序感，各项指标和节点状态一眼就能看明白。', time: '02:10' },
];

export const INITIAL_PERSONA_MEMORIES: Record<string, string[]> = {
  喜欢: ['晴朗通透的蓝白天空与建筑光影', '清爽有层次感的工业平面排版', '深夜和大家一起调试新功能'],
  不喜欢: ['敷衍的模板化套话', '毫无层次感挤作一团的文字'],
  在意: ['群聊上下文人物绑定不串台', '多节点心跳稳定不断连'],
  经历: ['完成了 56 帧六周年 PV 视觉风格学习与控制台重构', '帮群友整理了周末活动日程'],
};

export const INITIAL_SESSIONS: readonly MemorySession[] = [
  {
    key: 'dm:10001', label: '私聊 · 团长', channel: 'DM', turns: 48, updated: '2 分钟前',
    summary: '近期重点讨论了控制台从零组件化重构、明日方舟六周年圣洁蓝白平面设计风格以及多节点集群拓扑展示。',
    messages: [
      { role: 'user', text: '把控制台按圣洁蓝白风格和六周年 PV 的平面设计感完全重做吧。', time: '02:06' },
      { role: 'bot', text: '明白！我已经完整学习了 0:00–3:20 的 56 帧关键帧，融合圣环几何、克莱因蓝锚点与锐利墨黑排印，同时保证所有文字工整不错位。', time: '02:07' },
      { role: 'user', text: '原有功能不能少，还可以把多节点仲裁拓扑加上。', time: '02:08' },
      { role: 'bot', text: '全部 11 个主模块、清漪 12 个子面板和 4 节点仲裁拓扑都已完整组件化就绪。', time: '02:09' },
    ],
  },
  {
    key: 'group:104829101', label: '群 · 核心开发交流群', channel: 'GROUP', turns: 312, updated: '14 分钟前',
    summary: '群内围绕 Vite + React 组件化重构、Tailwind 设计 Token 同步与 Web/移动端响应式体验进行了技术讨论。',
    messages: [
      { role: 'user', text: '[团长] 移动端也要同步做好，最好有吸底导航栏。', time: '01:55' },
      { role: 'bot', text: '已经同步设计了桌面可折叠侧栏 + 移动端五栏吸底导航和滑出抽屉！', time: '01:56' },
    ],
  },
  {
    key: 'group:319482755', label: '群 · 周末吃火锅小分队', channel: 'GROUP', turns: 129, updated: '1 小时前',
    summary: '约定周六晚八点等阿衍下班后一起去吃火锅，五月负责提前取号。',
    messages: [
      { role: 'user', text: '[五月] 周六晚上大家几点能到？', time: '00:48' },
      { role: 'bot', text: '记得阿衍说要加班到八点，咱们约八点半刚好不赶趟。', time: '00:49' },
    ],
  },
];

export const INITIAL_STICKERS: readonly StickerItem[] = [
  { id: 'stk-01', emoji: '🕊️', title: '圣洁白鸽 · 礼貌打招呼', source: 'QQ收藏', calibrated: true, meaning: '友善开场或表达赞同，带一点优雅轻快的语气', tags: ['打招呼', '赞同', '优雅'], addedAt: '2026-12-05' },
  { id: 'stk-02', emoji: '🫖', title: '淡定喝茶 · 吃瓜围观', source: '群里', calibrated: true, meaning: '群里吵起来或有乐子时优雅围观，不下场拱火', tags: ['吃瓜', '冷静', '围观'], addedAt: '2026-12-04' },
  { id: 'stk-03', emoji: '✨', title: '灵光一闪 · 收到任务', source: 'QQ收藏', calibrated: true, meaning: '接到有趣任务或灵感迸发时的积极回应', tags: ['收到', '开心', '灵感'], addedAt: '2026-12-03' },
  { id: 'stk-04', emoji: '🫠', title: '加班融化 · 心疼打气', source: '群里', calibrated: false, meaning: '待校准：群友吐槽加班或累瘫时的共情安慰', tags: ['加班', '累', '安慰'], addedAt: '2026-12-02' },
  { id: 'stk-05', emoji: '🎯', title: '精准命中 · 拍手叫好', source: 'QQ收藏', calibrated: true, meaning: '精准猜中或方案一次通过时的赞叹', tags: ['精准', '赞', '通过'], addedAt: '2026-12-01' },
  { id: 'stk-06', emoji: '📌', title: '小本本记下 · 记进记忆', source: '群里', calibrated: false, meaning: '待校准：表示已经记住对方交代的事项', tags: ['记住', '笔记'], addedAt: '2026-11-30' },
];

export const BUILTIN_EMOJIS = [
  { id: '14', name: '微笑', glyph: '🙂' },
  { id: '21', name: '可爱', glyph: '😊' },
  { id: '76', name: '赞', glyph: '👍' },
  { id: '175', name: '汪汪', glyph: '🐶' },
  { id: '277', name: '吃瓜', glyph: '🍉' },
  { id: '319', name: '比心', glyph: '🫶' },
  { id: '182', name: '笑哭', glyph: '😂' },
  { id: '297', name: '拜托', glyph: '🙏' },
  { id: '311', name: '打Call', glyph: '📣' },
  { id: '318', name: '崇拜', glyph: '🤩' },
  { id: '324', name: '吃糖', glyph: '🍬' },
  { id: '344', name: '大怨种', glyph: '🙃' },
] as const;

export const INITIAL_MODELS: readonly ModelRoleDef[] = [
  { role: 'text', label: '文本对话·首选', model: 'qwen3.8-flash', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', configured: true, maxTokens: 2048, timeout: 60, effort: '', providerLabel: 'DashScope', purpose: '日常网页和 QQ 文字回复，优先保证响应速度和语感自然。' },
  { role: 'vision', label: '视觉识别', model: 'qwen-vl-max', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', configured: true, maxTokens: 1024, timeout: 90, effort: '', providerLabel: 'DashScope', purpose: '看图片、识字、理解陌生表情包与群友截图。' },
  { role: 'video', label: '视频理解 · Omni', model: 'qwen-omni-turbo', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', configured: true, maxTokens: 1024, timeout: 120, effort: '', providerLabel: 'Omni', purpose: '解析群聊与链接中的短视频画面与音频。' },
  { role: 'summary', label: '记忆摘要', model: 'qwen3.8-flash', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', configured: true, maxTokens: 1024, timeout: 60, effort: 'low', providerLabel: 'DashScope', purpose: '异步整理长会话历史并提取长期记忆条目。' },
  { role: 'deep', label: '深度长文', model: 'deepseek-reasoner', baseUrl: 'https://api.deepseek.com/v1', configured: true, maxTokens: 4096, timeout: 120, effort: 'medium', providerLabel: 'DeepSeek', purpose: '处理深度分析、长文创作与复杂推理任务。' },
  { role: 'sonnet', label: '长文备胎', model: 'claude-sonnet-4', baseUrl: 'https://api.anthropic.com/v1', configured: false, maxTokens: 4096, timeout: 120, effort: 'medium', providerLabel: 'Anthropic', purpose: '深度长文主通道不可用时的自动降级备胎。' },
  { role: 'flare', label: '图像生成·首选', model: 'flux-pro-1.1', baseUrl: 'https://api.example.com/v1/images/generations', configured: true, maxTokens: 0, timeout: 90, effort: '', providerLabel: 'Flare', purpose: '首选画图引擎，与资料检索流水线联动。' },
  { role: 'image', label: '图像生成·兜底', model: 'wanx2.1-t2i-turbo', baseUrl: 'https://dashscope.aliyuncs.com/api/v1', configured: true, maxTokens: 0, timeout: 90, effort: '', providerLabel: 'Wanx', purpose: '首选画图失败后的自动兜底生图通道。' },
  { role: 'tts', label: '语音合成 · TTS', model: 'cosyvoice-v2', baseUrl: 'https://dashscope.aliyuncs.com/api/v1', configured: true, maxTokens: 0, timeout: 60, effort: '', providerLabel: 'CosyVoice', purpose: '将文字回复合成为高拟真度语音条。' },
  { role: 'asr', label: '语音识别 · ASR', model: 'paraformer-realtime-v2', baseUrl: 'wss://dashscope.aliyuncs.com/api-ws/v1/inference', configured: true, maxTokens: 0, timeout: 60, effort: '', providerLabel: 'Paraformer', purpose: '把 QQ 或网页语音消息实时转写为文本。' },
];

export const ROUTE_CHAINS = [
  { name: '日常对话链路', code: 'CHAT-ROUTE', tiers: [{ idx: '①', name: 'qwen3.8-flash', tag: '首选 · 1.2s', active: true }, { idx: '②', name: 'deepseek-chat', tag: '慢速降级', active: false }, { idx: '③', name: 'local-fallback', tag: '离线兜底', active: false }] },
  { name: '图像创作链路', code: 'IMAGE-ROUTE', tiers: [{ idx: '①', name: 'flux-pro-1.1', tag: '首选画质', active: true }, { idx: '②', name: 'wanx2.1-t2i-turbo', tag: '快速兜底', active: false }, { idx: '③', name: 'agent-studio', tag: '智能体代画', active: false }] },
  { name: '语音交互链路', code: 'VOICE-ROUTE', tiers: [{ idx: '①', name: 'cosyvoice-v2', tag: '主音色', active: true }, { idx: '②', name: 'paraformer-v2', tag: '实时识别', active: true }, { idx: '③', name: 'text-only', tag: '纯文本降级', active: false }] },
] as const;

export const STYLE_BOOKS = [
  { key: 'BK-01', name: '拉特兰轻语 · 清冽对话语料', author: '内置精选 · 1,420 句', active: true },
  { key: 'BK-02', name: '深夜电台 · 柔和陪伴语料', author: '自定义语料 · 860 句', active: false },
  { key: 'BK-03', name: '轻快水群 · 短碎吐槽语料', author: '群聊脱敏 · 2,140 句', active: false },
] as const;

export const STYLE_TOOLS = [
  { id: 'search', name: '实时联网检索', scope: 'CLOUD', desc: '查询天气、新闻、百科与最新资讯，返回带出处摘要。' },
  { id: 'tarot', name: '星象塔罗占卜', scope: 'LOCAL', desc: '抽取三牌阵并结合当前语境生成轻松解读。' },
  { id: 'draw', name: '查证式画图流水线', scope: 'CLOUD', desc: '先查设定与参考，再汇报草图构思，允许随时喊停。' },
  { id: 'bili', name: 'B站视频摘要解析', scope: 'CLOUD', desc: '读取分享链接封面、章节与核心看点。' },
] as const;

export const VISITS_DATA = {
  total: 4286,
  uniqueIps: 186,
  today: 94,
  locations: 38,
  labels: ['11-30', '12-01', '12-02', '12-03', '12-04', '12-05', '12-06'],
  values: [42, 68, 55, 91, 78, 118, 94],
  rows: [
    { time: '2026-12-06 02:14:10', ip: '116.24.xx.82', path: '/admin/dashboard', ua: 'Chrome 134 · Windows', loc: '深圳' },
    { time: '2026-12-06 01:48:22', ip: '223.104.xx.19', path: '/admin/chat', ua: 'Safari · iOS 18', loc: '香港' },
    { time: '2026-12-06 01:12:05', ip: '183.15.xx.204', path: '/', ua: 'Edge 134 · Windows', loc: '广州' },
    { time: '2026-12-05 23:55:18', ip: '101.88.xx.77', path: '/admin/deployment', ua: 'Chrome 134 · macOS', loc: '上海' },
  ],
} as const;

export const INITIAL_TRACES: readonly TrainingTrace[] = [
  {
    id: 'TR-4092-A', time: '2026-12-06 01:42', group: '周末吃火锅小分队', kind: 'reschedule', flagged: true,
    summary: '识别到邀约改期：主体「阿衍」加班，陪同「五月」吃火锅延后至下班后',
    lines: ['[1] 团长 @五月: 让阿衍陪五月吃火锅', '[2] 阿衍(回#1): 我得加班到八点', '[3] 团长: 下班再吃火锅'],
  },
  {
    id: 'TR-4091-B', time: '2026-12-06 00:55', group: '核心开发交流群', kind: 'peer_invite', flagged: false,
    summary: '群友并行讨论，未误触发机器人强行插话',
    lines: ['[1] 团长: 明天下午一起测新控制台', '[2] 五月: 好呀，我顺便看下移动端抽屉'],
  },
];

export const INITIAL_TRAINING_SAMPLES: readonly TrainingSample[] = [
  { id: 'ANN-01', title: '群聊邀约-阿衍加班-五月吃火锅', kind: 'reschedule', subject: '阿衍', beneficiary: '五月', activity: '吃火锅', schedule: '加班', passed: true, note: '避免机器人误把自己代入同行者' },
  { id: 'ANN-02', title: '旁观者加入询问-那我呢', kind: 'inclusion', subject: '团长', beneficiary: '小夏', activity: '逛展', schedule: '周末', passed: true, note: '正确识别旁观者请求带队语义' },
];
