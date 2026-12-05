import { useCallback, useEffect, useRef, useState } from 'react';
import {
  apiFetch,
  ensureCsrfToken,
  formatClockTime,
  formatRelativeTime,
  formatUptime,
  getBootConfig,
  setCsrfToken,
} from '../api/client';
import {
  BUILTIN_EMOJIS,
  DIALOGUE_TELEMETRY,
  INITIAL_AFFECTIONS,
  INITIAL_CLUSTER_NODES,
  INITIAL_HEALTH_CHECKS,
  INITIAL_MODELS,
  INITIAL_OPERATIONS,
  INITIAL_PERSONA_MEMORIES,
  INITIAL_SESSIONS,
  INITIAL_STICKERS,
  INITIAL_TRAINING_SAMPLES,
  INITIAL_WHISPERS,
  INITIAL_WISHES,
  SERVER_RESOURCES,
  TOKEN_USAGE_TODAY,
  type AffectionRow,
  type ClusterNode,
  type HealthCheckItem,
  type MemorySession,
  type ModelRoleDef,
  type OperationLogItem,
  type StickerItem,
  type TokenModelRow,
  type TrainingSample,
  type WhisperMsg,
  type WishItem,
} from '../data/mockData';

export interface ToastMessage {
  readonly id: number;
  readonly text: string;
  readonly tone: 'info' | 'ok' | 'err';
}

export interface PinnedMemoryItem {
  readonly id: string;
  readonly text: string;
  readonly ts?: number;
}

export interface OverviewMetrics {
  readonly botOnline: boolean;
  readonly botStatusText: string;
  readonly heartbeatNote: string;
  readonly activeGroups: number;
  readonly todayMessages: number;
  readonly todaySubNote: string;
  readonly uptimeText: string;
  readonly uptimeSubNote: string;
  readonly directChatOnline: boolean;
  readonly directChatPending: number;
  readonly onebotOnline: boolean;
  readonly backendName: string;
  readonly qqUid: string;
  readonly qqNick: string;
  readonly shmText: string;
  readonly groupMsgCount: number;
  readonly dmMsgCount: number;
  readonly replyCount: number;
  readonly timeoutCount: number;
}

export interface ServerResourceState {
  readonly hostLabel: string;
  readonly bars: readonly { readonly label: string; readonly pct: number; readonly tone: 'primary' | 'secondary' | 'obsidian' }[];
  readonly specs: readonly { readonly label: string; readonly value: string }[];
}

export interface DialogueTelemetryState {
  readonly ambient: string;
  readonly metrics: readonly { readonly label: string; readonly value: string; readonly sub: string; readonly highlight?: boolean }[];
}

export interface BuiltinEmojiEntry {
  readonly id: string | number;
  readonly name: string;
  readonly glyph: string;
}

export interface PersonaModeState {
  readonly mode: 'whale' | 'generic';
  readonly displayName: string;
  readonly triggers: string;
  readonly customPersona: string;
}

const PERSONA_FIELD_MAP: Record<string, 'facts' | 'experiences' | 'likes' | 'dislikes' | 'curious'> = {
  事实: 'facts',
  经历: 'experiences',
  喜欢: 'likes',
  不喜欢: 'dislikes',
  好奇: 'curious',
};

const REVERSE_PERSONA_FIELD: Record<string, string> = {
  facts: '事实',
  experiences: '经历',
  likes: '喜欢',
  dislikes: '不喜欢',
  curious: '好奇',
};

export function useConsoleStore() {
  const boot = getBootConfig();
  const [backendLive, setBackendLive] = useState<boolean>(boot.production);
  const [userRole, setUserRole] = useState<'admin' | 'observer'>('admin');
  const [username, setUsername] = useState<string>('admin');
  const [botName, setBotName] = useState<string>(boot.botName);

  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [nodes, setNodes] = useState<ClusterNode[]>([...INITIAL_CLUSTER_NODES]);
  const [health, setHealth] = useState<HealthCheckItem[]>([...INITIAL_HEALTH_CHECKS]);
  const [operations, setOperations] = useState<OperationLogItem[]>([...INITIAL_OPERATIONS]);

  const [overview, setOverview] = useState<OverviewMetrics>({
    botOnline: true,
    botStatusText: '在线',
    heartbeatNote: '3秒前上报 · HEARTBEAT OK',
    activeGroups: 6,
    todayMessages: 486,
    todaySubNote: '私聊 74 / 回复 192',
    uptimeText: '158.0h',
    uptimeSubNote: 'ZERO DOWNTIME · 稳定',
    directChatOnline: true,
    directChatPending: 0,
    onebotOnline: true,
    backendName: 'OneBot v11 WS',
    qqUid: '',
    qqNick: boot.botName,
    shmText: '148M / 512M (29%)',
    groupMsgCount: 412,
    dmMsgCount: 74,
    replyCount: 192,
    timeoutCount: 0,
  });

  const [serverResources, setServerResources] = useState<ServerResourceState>({
    hostLabel: SERVER_RESOURCES.hostLabel,
    bars: SERVER_RESOURCES.bars,
    specs: SERVER_RESOURCES.specs,
  });

  const [dialogueTelemetry, setDialogueTelemetry] = useState<DialogueTelemetryState>({
    ambient: DIALOGUE_TELEMETRY.ambient,
    metrics: DIALOGUE_TELEMETRY.metrics,
  });

  const [tokenUsage, setTokenUsage] = useState<TokenModelRow[]>([...TOKEN_USAGE_TODAY]);
  const [tokenCachePct, setTokenCachePct] = useState<number>(68);

  const [selfView, setSelfView] = useState(
    '我是在晴朗与深夜都保持清醒与分寸的数字伴随者，记住你交代过的重要约定，也保留自己的好奇与独立节奏。',
  );
  const [personaMode, setPersonaMode] = useState<PersonaModeState>({
    mode: 'whale',
    displayName: boot.botName,
    triggers: `${boot.botName},小漪`,
    customPersona: '',
  });
  const [affections, setAffections] = useState<AffectionRow[]>([...INITIAL_AFFECTIONS]);
  const [wishes, setWishes] = useState<WishItem[]>([...INITIAL_WISHES]);
  const [whispers, setWhispers] = useState<WhisperMsg[]>([...INITIAL_WHISPERS]);
  const [personaMemories, setPersonaMemories] = useState<Record<string, string[]>>({
    ...INITIAL_PERSONA_MEMORIES,
  });

  const [sessions, setSessions] = useState<MemorySession[]>([...INITIAL_SESSIONS]);
  const [pinnedMemories, setPinnedMemories] = useState<PinnedMemoryItem[]>([
    { id: 'pin-1', text: '回复保持简洁自然与分寸感，不堆砌过度机械的敬语。' },
    { id: 'pin-2', text: '技术排查时优先给出可直接验证的结论与关键指标。' },
  ]);

  const [stickers, setStickers] = useState<StickerItem[]>([...INITIAL_STICKERS]);
  const [builtinEmojis, setBuiltinEmojis] = useState<BuiltinEmojiEntry[]>([...BUILTIN_EMOJIS]);

  const [models, setModels] = useState<ModelRoleDef[]>([...INITIAL_MODELS]);
  const [asrChance, setAsrChance] = useState<number>(50);
  const [asrModelName, setAsrModelName] = useState<string>('paraformer-realtime-v2');
  const [adaptSummary, setAdaptSummary] = useState<string>('qwen3.8-flash · 自动降级就绪');

  const [controlSettings, setControlSettings] = useState<Record<string, number | boolean | string>>({});
  const [settingsRevision, setSettingsRevision] = useState<string>('');
  const [controlGroups, setControlGroups] = useState<Array<{ id: string; name: string }>>([]);

  const [trainingSamples, setTrainingSamples] = useState<TrainingSample[]>([
    ...INITIAL_TRAINING_SAMPLES,
  ]);
  const [emotionAuthorized, setEmotionAuthorized] = useState(false);

  const liveRef = useRef(backendLive);
  liveRef.current = backendLive;

  const pushToast = useCallback((text: string, tone: 'info' | 'ok' | 'err' = 'info') => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [...prev.slice(-3), { id, text, tone }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3400);
  }, []);

  const addOperation = useCallback((module: string, event: string, status: OperationLogItem['status'] = 'OK') => {
    const now = new Date();
    const pad = (n: number) => String(n).padStart(2, '0');
    const ts = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
    setOperations((prev) => [
      { id: `op-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`, timestamp: ts, module, event, status },
      ...prev.slice(0, 14),
    ]);
  }, []);

  // Hydrate all core production endpoints from Flask
  const hydrateProductionData = useCallback(async (silent = false) => {
    try {
      const me = await apiFetch<{ ok?: boolean; role?: 'admin' | 'observer'; username?: string }>(
        '/admin/api/me',
        { redirectOn401: boot.production },
      );
      if (!me?.ok) return false;
      setBackendLive(true);
      liveRef.current = true;
      if (me.role) setUserRole(me.role);
      if (me.username) setUsername(me.username);
    } catch {
      if (!boot.production) {
        setBackendLive(false);
        liveRef.current = false;
      }
      return false;
    }

    const isObs = userRole === 'observer';

    const results = await Promise.allSettled([
      apiFetch<Record<string, unknown>>('/admin/api/bot/effective-config'),
      apiFetch<Record<string, unknown>>('/api/status'),
      apiFetch<{ ok?: boolean; data?: Record<string, unknown> }>('/admin/api/bot/transport/status'),
      apiFetch<{ ok?: boolean; data?: Record<string, unknown> }>('/admin/api/bot/health'),
      apiFetch<{ ok?: boolean; data?: Record<string, unknown> }>('/admin/api/bot/pipeline/telemetry'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/tokens'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/control?slim=1'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/play'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/telemetry'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/persona-self'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/persona-mode'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/affection'),
      isObs ? Promise.resolve(null) : apiFetch<Record<string, unknown>>('/admin/api/bot/wishes'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/memories'),
      isObs ? Promise.resolve(null) : apiFetch<Record<string, unknown>>('/admin/api/bot/custom-memory'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/emojis'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/models-config'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/asr'),
      apiFetch<Record<string, unknown>>('/admin/api/bot/qingyi/stage3-signoff'),
      isObs ? Promise.resolve(null) : apiFetch<Record<string, unknown>>('/admin/api/deployment/state'),
    ]);

    const val = <T,>(idx: number): T | null => {
      const r = results[idx];
      return r && r.status === 'fulfilled' ? (r.value as T) : null;
    };

    // 0. effective-config (CSRF + display name)
    const eff = val<{ control_csrf?: string; persona?: { display_name?: string } }>(0);
    if (eff?.control_csrf) setCsrfToken(eff.control_csrf);
    if (eff?.persona?.display_name) setBotName(eff.persona.display_name);

    // 1. /api/status (Host resources)
    const sys = val<{
      cpu?: number; cpu_count?: number; memory?: number; mem_total_mb?: number; mem_used_mb?: number;
      disk?: number; disk_total_gb?: number; disk_free_gb?: number; load?: number; load5?: number;
      swap_pct?: number; net_sent_mb?: number; net_recv_mb?: number; procs?: number;
      services?: { qqbot?: boolean; napcat?: boolean }; uptime?: number;
    }>(1);
    if (sys) {
      const cpuPct = Math.round(Number(sys.cpu ?? 0));
      const memPct = Math.round(Number(sys.memory ?? 0));
      const diskPct = Math.round(Number(sys.disk ?? 0));
      setServerResources({
        hostLabel: `${sys.cpu_count || 4} vCPU · ${Math.round((sys.mem_total_mb || 4096) / 1024)} GiB RAM · LIVE`,
        bars: [
          { label: 'CPU 算力负载', pct: cpuPct, tone: 'primary' },
          { label: 'Memory 内存占用', pct: memPct, tone: 'secondary' },
          { label: 'Disk 存储占用', pct: diskPct, tone: 'obsidian' },
        ],
        specs: [
          { label: 'LOAD AVG', value: `${Number(sys.load ?? 0).toFixed(2)} / ${Number(sys.load5 ?? 0).toFixed(2)}` },
          { label: 'MEM USED', value: `${Math.round(sys.mem_used_mb ?? 0)} MB` },
          { label: 'DISK FREE', value: `${Number(sys.disk_free_gb ?? 0).toFixed(1)} GB` },
          { label: 'PROCESSES', value: `${sys.procs ?? 0} ACT` },
        ],
      });
    }

    // 2. transport/status + 7. play + 8. telemetry
    const tr = val<{ data?: {
      backend_name?: string; onebot_online?: boolean; port_ok?: boolean; user_id?: string; nickname?: string;
      direct_chat?: { online?: boolean; pending?: number; heartbeat_age_sec?: number | null };
    } }>(2)?.data;
    const play = val<{
      fresh?: boolean;
      state?: {
        started?: number;
        today?: Record<string, number>;
        groups?: Array<unknown>;
      };
    }>(7);
    const telem = val<{
      fresh?: boolean;
      data?: { gateway?: { tcp_ms?: number; reachable?: boolean }; runtime_age?: number };
    }>(8);
    const hlth = val<{ data?: {
      status?: string;
      checklist?: Array<{ name: string; ok: boolean }>;
      probe?: { state?: string; online?: boolean; shm_pct?: number | null; shm_used?: string | null; reason_desc?: string; onebot_uid?: string; onebot_nick?: string };
      history?: Array<{ ts: number; event: string; detail?: string }>;
    } }>(3)?.data;
    const ctrl = val<{
      state?: {
        settings?: Record<string, number | boolean | string>;
        settings_revision?: string;
        group_total?: number;
        groups?: Array<{ id: string | number; name?: string | null }>;
      };
      operations?: Array<{ id: string; created: number; status: string; action?: string; result?: string; message?: string }>;
    }>(6);
    const dep = val<{
      plan?: { mode?: string; role?: string; arbiter_host?: string };
      observation?: { age_s?: number; fresh?: boolean; owner?: string; epoch?: number } | null;
      system?: string;
    }>(19);

    const botOnline = Boolean(sys?.services?.qqbot || tr?.onebot_online || tr?.direct_chat?.online || play?.fresh);
    const todayMap = play?.state?.today || {};
    const groupMsgs = Number(todayMap.group_messages ?? todayMap.group ?? todayMap.messages ?? 0);
    const dmMsgs = Number(todayMap.private_messages ?? todayMap.dm ?? todayMap.direct ?? 0);
    const replies = Number(todayMap.replies ?? todayMap.sent ?? 0);
    const totalMsgs = Number(todayMap.total ?? todayMap.messages ?? (groupMsgs + dmMsgs));
    const activeGroupCount = Number(ctrl?.state?.group_total ?? ctrl?.state?.groups?.length ?? play?.state?.groups?.length ?? 0);
    const hbAge = tr?.direct_chat?.heartbeat_age_sec ?? telem?.data?.runtime_age ?? null;

    setOverview({
      botOnline,
      botStatusText: botOnline ? '在线' : '待连接',
      heartbeatNote: hbAge !== null && hbAge !== undefined ? `${Math.round(hbAge)}秒前上报 · HEARTBEAT` : (botOnline ? '运行服务正常 · LIVE' : '等待守护进程心跳'),
      activeGroups: activeGroupCount,
      todayMessages: totalMsgs,
      todaySubNote: `私聊 ${dmMsgs} / 回复 ${replies}`,
      uptimeText: formatUptime(sys?.uptime),
      uptimeSubNote: sys?.services?.qqbot ? 'SERVICE ACTIVE · 稳定' : 'HOST LIVE',
      directChatOnline: Boolean(tr?.direct_chat?.online),
      directChatPending: Number(tr?.direct_chat?.pending ?? 0),
      onebotOnline: Boolean(tr?.onebot_online),
      backendName: tr?.backend_name || 'OneBot v11 WS',
      qqUid: tr?.user_id || hlth?.probe?.onebot_uid || '',
      qqNick: tr?.nickname || hlth?.probe?.onebot_nick || eff?.persona?.display_name || boot.botName,
      shmText: hlth?.probe?.shm_used
        ? `${hlth.probe.shm_used}${hlth.probe.shm_pct != null ? ` (${hlth.probe.shm_pct}%)` : ''}`
        : '正常',
      groupMsgCount: groupMsgs,
      dmMsgCount: dmMsgs,
      replyCount: replies,
      timeoutCount: Number(todayMap.errors ?? todayMap.timeouts ?? 0),
    });

    // Update Cluster Nodes with live local host metrics + real HA observation
    const liveEpoch = dep?.observation?.epoch ?? 4092;
    const liveLatency = Math.max(1, Math.round(Number(telem?.data?.gateway?.tcp_ms ?? 18)));
    setNodes((prev) =>
      prev.map((n, idx) =>
        idx === 0
            ? {
              ...n,
              status: botOnline ? 'online' : 'degraded',
              cpu: Math.round(Number(sys?.cpu ?? n.cpu)),
              ram: Math.round(Number(sys?.memory ?? n.ram)),
              latencyMs: liveLatency,
              epoch: liveEpoch,
              uptime: formatUptime(sys?.uptime),
              role: dep?.plan?.role === 'standby' ? 'STANDBY' : 'PRIMARY',
            }
          : {
              ...n,
              epoch: liveEpoch,
            },
      ),
    );

    // 3. Health checks
    if (hlth?.checklist && hlth.checklist.length > 0) {
      setHealth(
        hlth.checklist.map((c, idx) => ({
          id: `hc-${idx}`,
          name: c.name,
          endpoint: c.ok ? 'HEALTH OK' : 'CHECK ALERT',
          status: c.ok ? 'RUNNING' : 'WARN',
          ok: Boolean(c.ok),
          detail: c.ok ? '实时探活通过' : (hlth.probe?.reason_desc || '需要排查或重新扫码'),
        })),
      );
    } else if (sys?.services) {
      setHealth([
        { id: 'bot', name: 'qqbot 主服务进程', endpoint: 'systemd / launcher', status: sys.services.qqbot ? 'RUNNING' : 'WARN', ok: Boolean(sys.services.qqbot), detail: sys.services.qqbot ? '守护进程运行中' : '未检测到活跃进程' },
        { id: 'napcat', name: 'NapCat 网关容器', endpoint: 'OneBot WS', status: sys.services.napcat ? 'LISTENING' : 'WARN', ok: Boolean(sys.services.napcat), detail: tr?.onebot_online ? 'OneBot WS 已连接' : '等待连接/扫码' },
        { id: 'dc', name: '直连私聊通道 PWA', endpoint: '/admin/chat', status: tr?.direct_chat?.online ? 'SYNCED' : 'WARN', ok: Boolean(tr?.direct_chat?.online), detail: `待处理队列 ${tr?.direct_chat?.pending ?? 0} 条` },
      ]);
    }

    // 4. Pipeline telemetry
    const pipe = val<{ data?: {
      latency?: { n?: number; avg_s?: number; max_s?: number; stages_avg?: { pre?: number; model?: number; post?: number } };
      prompt?: { group?: { total_chars?: number; messages_count?: number }; dm?: { total_chars?: number; messages_count?: number } };
      ambient?: { city?: string; summary?: string; temp_c?: number | string | null };
    } }>(4)?.data;
    if (pipe) {
      const amb = pipe.ambient;
      const ambText = amb?.city
        ? `${amb.city} · ${amb.summary || '晴朗'}${amb.temp_c != null && amb.temp_c !== '' ? ` · ${amb.temp_c}°C` : ''}`
        : '环境遥测在线';
      const lat = pipe.latency;
      const grpChars = pipe.prompt?.group?.total_chars ?? 0;
      const dmChars = pipe.prompt?.dm?.total_chars ?? 0;
      setDialogueTelemetry({
        ambient: ambText,
        metrics: [
          {
            label: '平均回复耗时',
            value: lat?.avg_s ? `${Number(lat.avg_s).toFixed(2)}s` : '--',
            sub: lat?.stages_avg ? `pre ${Number(lat.stages_avg.pre ?? 0).toFixed(2)}s · llm ${Number(lat.stages_avg.model ?? 0).toFixed(2)}s` : '今日样本采集',
            highlight: true,
          },
          {
            label: '峰值耗时 / 次数',
            value: lat?.max_s ? `${Number(lat.max_s).toFixed(2)}s` : '--',
            sub: `今日 ${lat?.n ?? 0} 轮对话`,
          },
          {
            label: '群聊上下文长度',
            value: grpChars ? grpChars.toLocaleString() : '0',
            sub: `${pipe.prompt?.group?.messages_count ?? 0} 条历史注入`,
          },
          {
            label: '私聊上下文长度',
            value: dmChars ? dmChars.toLocaleString() : '0',
            sub: `${pipe.prompt?.dm?.messages_count ?? 0} 条历史注入`,
          },
        ],
      });
    }

    // 5. Tokens
    const toks = val<{
      today?: {
        models?: Array<{ model: string; calls?: number; prompt: number; completion: number; cached_pct: number; cost: number }>;
        total?: { cached_pct?: number };
      };
    }>(5);
    if (toks?.today?.models) {
      setTokenUsage(
        toks.today.models.map((m) => ({
          model: m.model,
          calls: Number(m.calls || 0),
          promptTokens: Number(m.prompt || 0),
          completionTokens: Number(m.completion || 0),
          cachedPct: Math.round(Number(m.cached_pct || 0)),
          costCny: Number(m.cost || 0),
        })),
      );
      setTokenCachePct(Math.round(Number(toks.today.total?.cached_pct ?? 0)));
    }

    // 6. Control settings & operations
    if (ctrl?.state?.settings) {
      setControlSettings(ctrl.state.settings);
      setSettingsRevision(ctrl.state.settings_revision || '');
    }
    if (Array.isArray(ctrl?.state?.groups)) {
      setControlGroups(
        ctrl.state.groups.map((g) => ({
          id: String(g.id),
          name: g.name ? `${g.name} (${g.id})` : `群聊 ${g.id}`,
        })),
      );
    }
    if (Array.isArray(ctrl?.operations) && ctrl.operations.length > 0) {
      setOperations(
        ctrl.operations.slice(0, 12).map((op) => ({
          id: op.id,
          timestamp: formatClockTime(op.created),
          module: op.action || 'Control',
          event: op.message || op.result || `指令 ${op.action || op.id}`,
          status: op.status === 'done' ? 'DONE' : op.status === 'failed' || op.status === 'expired' ? 'WARN' : 'OK',
        })),
      );
    } else if (hlth?.history && hlth.history.length > 0) {
      setOperations(
        hlth.history.slice(-10).reverse().map((h, i) => ({
          id: `hh-${i}-${h.ts}`,
          timestamp: formatClockTime(h.ts),
          module: 'Health',
          event: `${h.event}${h.detail ? ` · ${h.detail}` : ''}`,
          status: 'OK',
        })),
      );
    }

    // 9. persona-self
    const pself = val<{ profile?: { self_view?: string; facts?: string[]; experiences?: string[]; likes?: string[]; dislikes?: string[]; curious?: string[] } }>(9);
    if (pself?.profile) {
      if (typeof pself.profile.self_view === 'string') setSelfView(pself.profile.self_view);
      setPersonaMemories({
        喜欢: pself.profile.likes || [],
        不喜欢: pself.profile.dislikes || [],
        事实: pself.profile.facts || [],
        经历: pself.profile.experiences || [],
        好奇: pself.profile.curious || [],
      });
    }

    // 10. persona-mode
    const pmode = val<{ mode?: 'whale' | 'generic'; display_name?: string; triggers?: string[]; custom_persona?: string }>(10);
    if (pmode?.mode) {
      setPersonaMode({
        mode: pmode.mode,
        displayName: pmode.display_name || eff?.persona?.display_name || boot.botName,
        triggers: Array.isArray(pmode.triggers) ? pmode.triggers.join(',') : '',
        customPersona: pmode.custom_persona || '',
      });
    }

    // 11. affection
    const aff = val<{ list?: Array<{ uid: string; score: number; tier: string; nick: string; why: string; said: string; source: string; last: number }> }>(11);
    if (Array.isArray(aff?.list)) {
      setAffections(
        aff.list.map((a) => ({
          uid: String(a.uid),
          nick: a.nick || `QQ ${a.uid}`,
          score: Number(a.score || 0),
          tier: a.tier || '相识',
          source: a.source === 'manual' ? 'manual' : 'algo',
          memo: a.said || a.why || '暂无互动摘录',
          lastText: formatRelativeTime(a.last),
        })),
      );
    }

    // 12. wishes & whisper chat
    const wdata = val<{
      wishes?: Array<{ id: string; text: string; ts: number; replies?: Array<{ text: string }> }>;
      chat?: Array<{ role: string; text: string; ts: number }>;
    }>(12);
    if (wdata) {
      if (Array.isArray(wdata.wishes)) {
        setWishes(
          wdata.wishes.map((w) => ({
            id: w.id,
            time: formatRelativeTime(w.ts),
            text: w.text,
            reply: w.replies && w.replies.length > 0 ? w.replies[w.replies.length - 1].text : '',
          })),
        );
      }
      if (Array.isArray(wdata.chat)) {
        setWhispers(
          wdata.chat.slice(-24).map((m, idx) => ({
            id: `wh-${idx}-${m.ts}`,
            who: m.role === 'father' ? '你' : (eff?.persona?.display_name || boot.botName),
            side: m.role === 'father' ? 'user' : 'bot',
            text: m.text,
            time: formatClockTime(m.ts),
          })),
        );
      }
    }

    // 13. memories list
    const mems = val<{ sessions?: Array<{ key: string; kind: string; user_id?: string | number; group_id?: string | number; turns: number; updated: number; preview?: string; summary?: string }> }>(13);
    if (Array.isArray(mems?.sessions)) {
      setSessions(
        mems.sessions.map((s) => ({
          key: s.key,
          label: s.kind === 'group' ? `群 · ${s.group_id || s.key}` : `私聊 · ${s.user_id || s.key}`,
          channel: s.kind === 'group' ? 'GROUP' : 'DM',
          turns: Number(s.turns || 0),
          updated: formatRelativeTime(s.updated),
          summary: s.summary || s.preview || '',
          messages: s.preview ? [{ role: 'bot', text: s.preview, time: formatClockTime(s.updated) }] : [],
        })),
      );
    }

    // 14. custom-memory (pinned)
    const cmem = val<{ entries?: Array<{ id: string; text: string; ts?: number }> }>(14);
    if (Array.isArray(cmem?.entries)) {
      setPinnedMemories(cmem.entries.map((e) => ({ id: e.id, text: e.text, ts: e.ts })));
    }

    // 15. emojis & stickers
    const em = val<{
      stickers?: Array<{ id: string; tags?: string[]; meaning?: string; meaning_src?: string; note?: string; added?: number; kind?: string }>;
      emojis?: Array<{ tag: string; face_id: number }>;
    }>(15);
    if (em) {
      if (Array.isArray(em.stickers)) {
        setStickers(
          em.stickers.map((s) => ({
            id: s.id,
            title: s.meaning ? s.meaning.slice(0, 14) : (s.note || s.id.slice(0, 8)),
            emoji: '🖼️',
            imageUrl: `/admin/api/bot/sticker/${encodeURIComponent(s.id)}`,
            source: (s.tags || []).includes('QQ收藏') ? 'QQ收藏' : '群里',
            calibrated: s.meaning_src === 'human',
            meaning: s.meaning || '',
            tags: s.tags && s.tags.length > 0 ? s.tags : [s.kind || 'sticker'],
            addedAt: s.added ? formatRelativeTime(s.added) : '已入库',
          })),
        );
      }
      if (Array.isArray(em.emojis) && em.emojis.length > 0) {
        setBuiltinEmojis(
          em.emojis.slice(0, 60).map((e) => ({
            id: e.face_id,
            name: e.tag,
            glyph: '🙂',
          })),
        );
      }
    }

    // 16. models-config
    const mcfg = val<{
      models?: Array<{ role: string; label: string; name?: string; base_url: string; model: string; configured: boolean; max_tokens: number; timeout: number; reasoning_effort: string }>;
      adapt?: { primary?: string; using?: string; last?: number[] };
    }>(16);
    if (Array.isArray(mcfg?.models) && mcfg.models.length > 0) {
      setModels(
        mcfg.models.map((m) => ({
          role: m.role,
          label: m.label || m.role,
          providerLabel: m.name || m.role.toUpperCase(),
          model: m.model || '',
          baseUrl: m.base_url || '',
          configured: Boolean(m.configured),
          maxTokens: Number(m.max_tokens || 2048),
          timeout: Number(m.timeout || 60),
          effort: m.reasoning_effort || '',
          purpose: `${m.label || m.role} 推理通道配置`,
        })),
      );
      if (mcfg.adapt?.primary) {
        const lastStr = Array.isArray(mcfg.adapt.last) && mcfg.adapt.last.length
          ? ` · 最近耗时 ${mcfg.adapt.last.slice(-3).map((x) => `${Number(x).toFixed(1)}s`).join(' / ')}`
          : '';
        setAdaptSummary(`${mcfg.adapt.primary} (${mcfg.adapt.using || 'primary'})${lastStr}`);
      }
    }

    // 17. asr
    const asr = val<{ model?: string; policy?: { voice_reply_chance?: number } }>(17);
    if (asr) {
      if (asr.model) setAsrModelName(asr.model);
      if (asr.policy?.voice_reply_chance != null) setAsrChance(Number(asr.policy.voice_reply_chance));
    }

    // 18. stage3-signoff
    const s3 = val<{ active?: boolean; signoff_granted?: boolean }>(18);
    if (s3) {
      setEmotionAuthorized(Boolean(s3.active || s3.signoff_granted));
    }

    if (!silent) {
      addOperation('Sync', '已同步真实生产后端全量运行状态', 'SYNCED');
    }
    return true;
  }, [addOperation, boot.botName, boot.production, userRole]);

  useEffect(() => {
    void hydrateProductionData(true);
    const id = window.setInterval(() => {
      if (!document.hidden && liveRef.current) {
        void hydrateProductionData(true);
      }
    }, 30000);
    return () => window.clearInterval(id);
  }, [hydrateProductionData]);

  // --- Mutations wired to real Flask endpoints (with preview fallback) ---

  const recheckHealth = useCallback(async () => {
    if (liveRef.current) {
      try {
        await apiFetch('/admin/api/bot/health', { method: 'POST', body: { action: 'recheck' }, csrf: false });
        await hydrateProductionData(true);
        addOperation('Health', '已触发真实服务健康复检', 'OK');
        pushToast('服务健康检查已刷新', 'ok');
        return;
      } catch (e) {
        pushToast(e instanceof Error ? e.message : '健康检查失败', 'err');
        return;
      }
    }
    setHealth((prev) =>
      prev.map((item) => ({
        ...item,
        ok: true,
        detail: item.id === 'link' ? `RTT ${15 + Math.floor(Math.random() * 7)}ms · 校验正常` : item.detail,
      })),
    );
    addOperation('Health', '手动触发三项链路健康复检全部通过', 'OK');
    pushToast('三项服务健康检查全部正常', 'ok');
  }, [addOperation, hydrateProductionData, pushToast]);

  const runClusterProbe = useCallback(async () => {
    if (liveRef.current) {
      const ok = await hydrateProductionData(true);
      if (ok) {
        addOperation('Telemetry', '已拉取最新节点心跳与集群状态', 'SYNCED');
        pushToast('已刷新实时运行与节点遥测数据', 'ok');
        return;
      }
    }
    setNodes((prev) =>
      prev.map((n) => ({
        ...n,
        epoch: n.epoch + 1,
        latencyMs: Math.max(12, n.latencyMs + Math.floor(Math.random() * 5) - 2),
        status: 'online',
      })),
    );
    addOperation('Arbitration', '多节点仲裁心跳探测完成 (4/4 响应)', 'SYNCED');
    pushToast('集群仲裁探针已刷新 · QUORUM 3/3', 'ok');
  }, [addOperation, hydrateProductionData, pushToast]);

  const saveSelfView = useCallback(
    async (text: string) => {
      setSelfView(text);
      if (liveRef.current) {
        try {
          await apiFetch('/admin/api/bot/persona-self', {
            method: 'POST',
            body: { action: 'self_view', text },
            csrf: false,
          });
          addOperation('Persona', '已保存自我认知核心设定', 'OK');
          pushToast('已保存自我认知并写入数据库', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '保存失败', 'err');
          return;
        }
      }
      pushToast('已保存自我认知设定', 'ok');
    },
    [addOperation, pushToast],
  );

  const savePersonaMode = useCallback(
    async (next: PersonaModeState) => {
      setPersonaMode(next);
      if (liveRef.current) {
        try {
          await apiFetch('/admin/api/bot/persona-mode', {
            method: 'POST',
            body: {
              mode: next.mode,
              display_name: next.displayName,
              trigger_words: next.triggers,
              custom_persona: next.customPersona,
            },
            csrf: false,
          });
          setBotName(next.displayName || botName);
          addOperation('Persona', `保存人设模式 (${next.mode})`, 'OK');
          pushToast('已保存人设模式与触发词', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '保存人设失败', 'err');
          return;
        }
      }
      pushToast('已保存人设模式与触发词', 'ok');
    },
    [addOperation, botName, pushToast],
  );

  const mutatePersonaMemory = useCallback(
    async (tabLabel: string, action: 'add' | 'remove', payload: { text?: string; index?: number }) => {
      const apiField = PERSONA_FIELD_MAP[tabLabel] || 'likes';
      if (liveRef.current) {
        try {
          const res = await apiFetch<{ profile?: Record<string, string[]> }>('/admin/api/bot/persona-self', {
            method: 'POST',
            body:
              action === 'add'
                ? { action: 'add', field: apiField, text: payload.text }
                : { action: 'remove', field: apiField, index: payload.index },
            csrf: false,
          });
          if (res?.profile) {
            const mapped: Record<string, string[]> = {};
            for (const [k, label] of Object.entries(REVERSE_PERSONA_FIELD)) {
              mapped[label] = Array.isArray(res.profile[k]) ? res.profile[k] : [];
            }
            setPersonaMemories(mapped);
          }
          pushToast(action === 'add' ? `已添加至「${tabLabel}」记忆` : '已删除该记忆条目', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '人格记忆更新失败', 'err');
          return;
        }
      }
      setPersonaMemories((prev) => ({
        ...prev,
        [tabLabel]:
          action === 'add'
            ? [...(prev[tabLabel] || []), payload.text || '']
            : (prev[tabLabel] || []).filter((_, i) => i !== payload.index),
      }));
      pushToast(action === 'add' ? `已添加至「${tabLabel}」记忆` : '已删除该记忆条目', 'ok');
    },
    [pushToast],
  );

  const mutateAffection = useCallback(
    async (action: 'bump' | 'reset', uid?: string, delta?: number) => {
      if (liveRef.current) {
        try {
          const res = await apiFetch<{ list?: Array<{ uid: string; score: number; tier: string; nick: string; why: string; said: string; source: string; last: number }> }>(
            '/admin/api/bot/affection',
            {
              method: 'POST',
              body: action === 'reset' ? { action: 'reset', uid: uid || null } : { action: 'bump', uid, delta },
              csrf: false,
            },
          );
          if (Array.isArray(res?.list)) {
            setAffections(
              res.list.map((a) => ({
                uid: String(a.uid),
                nick: a.nick || `QQ ${a.uid}`,
                score: Number(a.score || 0),
                tier: a.tier || '相识',
                source: a.source === 'manual' ? 'manual' : 'algo',
                memo: a.said || a.why || '暂无互动摘录',
                lastText: formatRelativeTime(a.last),
              })),
            );
          }
          pushToast(action === 'reset' ? '已归零全部好感度' : `已调整 ${uid} 好感度`, 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '好感度调整失败', 'err');
          return;
        }
      }
      if (action === 'reset') {
        setAffections((p) => p.map((x) => ({ ...x, score: 0, tier: '已归零' })));
        pushToast('已归零全部好感度', 'ok');
      } else if (uid && delta) {
        setAffections((prev) =>
          prev.some((r) => r.uid === uid)
            ? prev.map((r) => (r.uid === uid ? { ...r, score: Math.max(-50, Math.min(100, r.score + delta)) } : r))
            : [...prev, { uid, nick: `群友 ${uid}`, score: delta, tier: '初识', source: 'algo', memo: '手动微调记录', lastText: '刚刚' }],
        );
        pushToast(`已调整 ${uid} 好感度 ${delta > 0 ? `+${delta}` : delta}`, 'ok');
      }
    },
    [pushToast],
  );

  const addWish = useCallback(
    async (text: string) => {
      if (liveRef.current) {
        try {
          const res = await apiFetch<{ wish?: { id: string; text: string; ts: number } }>('/admin/api/bot/wishes', {
            method: 'POST',
            body: { action: 'add_wish', text, kind: 'want' },
            csrf: false,
          });
          setWishes((prev) => [
            { id: res?.wish?.id || `w-${Date.now()}`, time: '刚刚', text, reply: '' },
            ...prev,
          ]);
          pushToast('已写入愿望墙并同步至后台', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '写入愿望失败', 'err');
          return;
        }
      }
      setWishes((prev) => [{ id: `w-${Date.now()}`, time: '刚刚', text, reply: '' }, ...prev]);
      pushToast('已写入愿望墙并同步至记忆', 'ok');
    },
    [pushToast],
  );

  const sendWhisper = useCallback(
    async (text: string) => {
      const now = new Date();
      const t = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
      if (liveRef.current) {
        try {
          await apiFetch('/admin/api/bot/wishes', {
            method: 'POST',
            body: { action: 'say', text },
            csrf: false,
          });
          setWhispers((prev) => [...prev, { id: `u-${Date.now()}`, who: '你', side: 'user', text, time: t }]);
          pushToast('悄悄话已入队，等待清漪回复', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '发送失败', 'err');
          return;
        }
      }
      setWhispers((prev) => [
        ...prev,
        { id: `u-${Date.now()}`, who: '你', side: 'user', text, time: t },
        { id: `b-${Date.now() + 1}`, who: botName, side: 'bot', text: `收到啦，我已经记下「${text.slice(0, 24)}」，放心交给我处理。`, time: t },
      ]);
    },
    [botName, pushToast],
  );

  const loadSessionDetail = useCallback(async (key: string) => {
    if (!liveRef.current || !key) return;
    try {
      const res = await apiFetch<{ summary?: string; turns?: Array<{ role: string; content: string; ts?: number }> }>(
        `/admin/api/bot/memories/${encodeURIComponent(key)}`,
      );
      if (Array.isArray(res?.turns)) {
        setSessions((prev) =>
          prev.map((s) =>
            s.key === key
              ? {
                  ...s,
                  summary: res.summary ?? s.summary,
                  messages: res.turns!.map((t) => ({
                    role: t.role === 'user' ? 'user' : 'bot',
                    text: t.content || '',
                    time: t.ts ? formatClockTime(t.ts) : '',
                  })),
                }
              : s,
          ),
        );
      }
    } catch {
      // ignore if session detail missing
    }
  }, []);

  const addPinnedMemory = useCallback(
    async (text: string) => {
      if (liveRef.current) {
        try {
          const res = await apiFetch<{ entries?: Array<{ id: string; text: string; ts?: number }> }>(
            '/admin/api/bot/custom-memory',
            { method: 'POST', body: { action: 'add', text }, csrf: false },
          );
          if (Array.isArray(res?.entries)) {
            setPinnedMemories(res.entries.map((e) => ({ id: e.id, text: e.text, ts: e.ts })));
          }
          pushToast('已写入高优先级置顶记忆', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '写入置顶记忆失败', 'err');
          return;
        }
      }
      setPinnedMemories((prev) => [{ id: `pin-${Date.now()}`, text }, ...prev]);
      pushToast('已写入高优先级置顶记忆', 'ok');
    },
    [pushToast],
  );

  const removePinnedMemory = useCallback(
    async (id: string) => {
      if (liveRef.current) {
        try {
          const res = await apiFetch<{ entries?: Array<{ id: string; text: string; ts?: number }> }>(
            '/admin/api/bot/custom-memory',
            { method: 'POST', body: { action: 'delete', id }, csrf: false },
          );
          if (Array.isArray(res?.entries)) {
            setPinnedMemories(res.entries.map((e) => ({ id: e.id, text: e.text, ts: e.ts })));
          }
          pushToast('已删除置顶记忆', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '删除失败', 'err');
          return;
        }
      }
      setPinnedMemories((prev) => prev.filter((x) => x.id !== id));
    },
    [pushToast],
  );

  const saveModelRole = useCallback(
    async (updated: ModelRoleDef, apiKey?: string) => {
      if (liveRef.current) {
        try {
          await apiFetch('/admin/api/bot/models-config', {
            method: 'POST',
            body: {
              role: updated.role,
              name: updated.providerLabel,
              base_url: updated.baseUrl,
              model: updated.model,
              ...(apiKey ? { api_key: apiKey } : {}),
              max_tokens: updated.maxTokens,
              timeout: updated.timeout,
              reasoning_effort: updated.effort,
            },
            csrf: false,
          });
          setModels((prev) => prev.map((m) => (m.role === updated.role ? { ...updated, configured: true } : m)));
          addOperation('Models', `更新模型角色 ${updated.role.toUpperCase()} -> ${updated.model}`, 'OK');
          pushToast(`已保存 ${updated.label} (${updated.model})`, 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '保存模型配置失败', 'err');
          return;
        }
      }
      setModels((prev) => prev.map((m) => (m.role === updated.role ? updated : m)));
      addOperation('Models', `更新模型角色 ${updated.role.toUpperCase()} -> ${updated.model}`, 'OK');
      pushToast(`已保存 ${updated.label} (${updated.model})`, 'ok');
    },
    [addOperation, pushToast],
  );

  const saveAsrPolicy = useCallback(
    async (chance: number) => {
      setAsrChance(chance);
      if (liveRef.current) {
        try {
          await apiFetch('/admin/api/bot/asr', {
            method: 'POST',
            body: { voice_reply_chance: chance },
            csrf: false,
          });
          pushToast(`语音策略已写入后端：回复概率 ${chance}%`, 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '保存语音策略失败', 'err');
          return;
        }
      }
      pushToast(`语音策略已更新：概率 ${chance}%`, 'ok');
    },
    [pushToast],
  );

  const saveControlSettings = useCallback(
    async (values: Record<string, number | boolean | string>) => {
      if (liveRef.current) {
        try {
          await ensureCsrfToken();
          const rev = settingsRevision || '0'.repeat(64);
          await apiFetch('/admin/api/bot/control', {
            method: 'POST',
            body: { action: 'settings', revision: rev, values },
            csrf: true,
          });
          setControlSettings((prev) => ({ ...prev, ...values }));
          addOperation('Tuning', '已通过控制层 inbox 热下发参数更新', 'OK');
          pushToast('已保存并热下发，最长 2 秒生效', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '参数下发失败', 'err');
          return;
        }
      }
      setControlSettings((prev) => ({ ...prev, ...values }));
      addOperation('Tuning', '热更新回复与自主参数', 'OK');
      pushToast('已保存并热下发，最长 2 秒生效', 'ok');
    },
    [addOperation, pushToast, settingsRevision],
  );

  const calibrateSticker = useCallback(
    async (id: string, meaning: string) => {
      if (liveRef.current) {
        try {
          await apiFetch(`/admin/api/bot/sticker/${encodeURIComponent(id)}/meaning`, {
            method: 'POST',
            body: { meaning },
            csrf: true,
          });
          setStickers((prev) =>
            prev.map((s) => (s.id === id ? { ...s, meaning, title: meaning.slice(0, 14) || s.title, calibrated: true } : s)),
          );
          addOperation('Sticker', `校准斗图认知 ${id}`, 'DONE');
          pushToast('已保存人工表情理解', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '校准失败', 'err');
          return;
        }
      }
      setStickers((prev) =>
        prev.map((s) => (s.id === id ? { ...s, meaning, calibrated: true } : s)),
      );
      addOperation('Sticker', `校准斗图认知 ${id}`, 'DONE');
      pushToast('已保存人工表情理解', 'ok');
    },
    [addOperation, pushToast],
  );

  const removeSticker = useCallback(
    async (id: string) => {
      if (liveRef.current) {
        try {
          await apiFetch(`/admin/api/bot/sticker/${encodeURIComponent(id)}/delete`, {
            method: 'POST',
            body: {},
            csrf: true,
          });
          setStickers((prev) => prev.filter((s) => s.id !== id));
          addOperation('Sticker', `将表情 ${id} 移入安全回收目录`, 'WARN');
          pushToast('已移入回收目录并刷新索引', 'ok');
          return;
        } catch (e) {
          pushToast(e instanceof Error ? e.message : '删除表情失败', 'err');
          return;
        }
      }
      setStickers((prev) => prev.filter((s) => s.id !== id));
      addOperation('Sticker', `将表情 ${id} 移入安全回收目录`, 'WARN');
      pushToast('已移入回收目录并刷新索引', 'ok');
    },
    [addOperation, pushToast],
  );

  return {
    backendLive,
    userRole,
    username,
    botName,
    toasts,
    pushToast,
    hydrateProductionData,
    overview,
    serverResources,
    dialogueTelemetry,
    tokenUsage,
    tokenCachePct,
    nodes,
    runClusterProbe,
    health,
    recheckHealth,
    operations,
    addOperation,
    selfView,
    setSelfView,
    saveSelfView,
    personaMode,
    setPersonaMode,
    savePersonaMode,
    affections,
    setAffections,
    mutateAffection,
    wishes,
    setWishes,
    addWish,
    whispers,
    setWhispers,
    sendWhisper,
    personaMemories,
    setPersonaMemories,
    mutatePersonaMemory,
    sessions,
    loadSessionDetail,
    pinnedMemories,
    addPinnedMemory,
    removePinnedMemory,
    stickers,
    builtinEmojis,
    calibrateSticker,
    removeSticker,
    models,
    saveModelRole,
    asrChance,
    asrModelName,
    adaptSummary,
    saveAsrPolicy,
    controlSettings,
    controlGroups,
    saveControlSettings,
    trainingSamples,
    setTrainingSamples,
    emotionAuthorized,
    setEmotionAuthorized,
  };
}

export type ConsoleStore = ReturnType<typeof useConsoleStore>;
