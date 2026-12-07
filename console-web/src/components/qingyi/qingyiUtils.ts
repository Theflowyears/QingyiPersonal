export interface RawQingyiStage {
  readonly id: string;
  readonly name?: string;
  readonly purpose?: string;
}

export interface RawQingyiTask {
  readonly id: string;
  readonly title: string;
  readonly stage: string;
  readonly implementation?: string;
  readonly engineering?: string;
  readonly organic?: string;
  readonly authorization?: string;
  readonly release_ready?: boolean;
  readonly dev_ready?: boolean;
  readonly manual_review?: boolean;
  readonly blocked_by?: string[];
  readonly acceptance_requires?: string[];
}

export interface RawPreflightCheck {
  readonly id: string;
  readonly status?: string;
  readonly message?: string;
  readonly counts?: Record<string, unknown>;
  readonly observed?: Record<string, unknown>;
  readonly limitations?: string[];
}

export interface QingyiOverviewPayload {
  readonly ok?: boolean;
  readonly latest_job?: { run_id?: string; state?: string; started?: number; error?: string } | null;
  readonly report?: {
    run_id?: string;
    catalog_version?: string;
    checked_at?: string | number;
    scope_status?: string;
    binding_digest?: string;
    data_identity_digest?: string;
    checks?: RawPreflightCheck[];
    stages?: RawQingyiStage[];
    tasks?: RawQingyiTask[];
  } | null;
  readonly current_progress?: {
    stages?: RawQingyiStage[];
    tasks?: RawQingyiTask[];
    validation?: { ok?: boolean; reason?: string };
    freshness?: { engineering?: string; organic?: string; report?: string };
    stale_reasons?: string[];
  };
  readonly report_source?: string;
  readonly identity?: {
    binding_digest?: string;
    data_identity_digest?: string;
    catalog_version?: string;
  };
  readonly next?: {
    at?: string;
    doable?: string[];
    approval?: string[];
  };
  readonly approvals?: Record<string, string>;
  readonly takeover?: {
    active?: boolean;
    granted?: boolean;
    signoff_granted?: boolean;
    ready?: boolean | null;
    mode?: string;
    source?: string;
    reasons?: string[];
  };
  readonly stages?: RawQingyiStage[];
  readonly tasks?: RawQingyiTask[];
  readonly validation?: { ok?: boolean; reason?: string };
}

export interface Stage3SignoffPayload {
  readonly ok?: boolean;
  readonly active?: boolean;
  readonly signoff_granted?: boolean;
  readonly granted?: boolean;
  readonly mode?: string;
  readonly source?: string;
  readonly reasons?: string[];
  readonly signoff?: { at?: string; by?: string; granted?: boolean; mode?: string; note?: string };
}

export interface ReadinessCheckItem {
  readonly key: string;
  readonly status: string;
  readonly observed?: unknown;
  readonly reason?: string;
}

export interface ReadinessPayload {
  readonly ok?: boolean;
  readonly error?: string;
  readonly checked_at?: number;
  readonly phase25?: {
    readonly status?: string;
    readonly window_seconds?: number;
    readonly blockers?: string[];
    readonly checks?: ReadinessCheckItem[];
    readonly history_checks?: ReadinessCheckItem[];
    readonly observation?: { status?: string; label?: string; reason?: string; boundary_at?: number };
    readonly observation_release?: { valid?: boolean; reason?: string; deployed_at?: number };
  };
}

export interface CapabilitiesPayload {
  readonly ok?: boolean;
  readonly active_memory_requests?: number;
  readonly capabilities?: Record<string, Record<string, boolean>>;
  readonly definitions?: Record<string, string>;
  readonly evaluation?: {
    passed?: number;
    total?: number;
    failed?: number;
    cases?: Array<{ name?: string; passed?: boolean; expected?: unknown; actual?: unknown }>;
  };
  readonly worldbook?: { entries?: number; trust_level?: string; license_status?: string };
  readonly requests?: Array<{
    request_sha256?: string;
    scene?: string;
    runtime?: { status?: string; correction?: string; queries?: unknown[]; filtered?: unknown; paths?: unknown[] };
    selected?: Array<{ id?: string; kind?: string; visibility?: string; present?: boolean }>;
  }>;
  readonly governance?: { assets?: Array<{ asset?: string; category?: string; source_quality?: string }> };
}

export interface EvidenceIntervenePayload {
  readonly ok?: boolean;
  readonly self_view?: { total?: number; in_window?: number; last_age_hours?: number | null; last_ts?: number | null };
  readonly consolidation?: { mode?: string; at?: number; result?: { ok?: boolean; changed?: boolean; count?: number; reason?: string } };
  readonly unlinked?: Array<{ id: string; kind?: string; state?: string; scope?: string; session?: string; refs?: unknown[]; created?: number }>;
}

export interface AnnotateQueuePayload {
  readonly ok?: boolean;
  readonly status?: {
    annotated?: number;
    reviewed?: number;
    memory_provenance?: { total?: number; sourced?: number; status?: string };
  };
  readonly samples?: Array<{
    store: string;
    id: string;
    kind?: string;
    group_id?: string | number | null;
    text: string;
    candidates?: Array<{
      id: string;
      actor?: string;
      ts?: number;
      text?: string;
      image_only?: boolean;
      images?: string[];
      score?: number;
    }>;
  }>;
}

export interface OrganicHistoryItem {
  readonly at?: string;
  readonly gates?: Record<string, { status?: string; observed?: Record<string, unknown> }>;
}

export const RD_KEYS: Record<string, string> = {
  ledger_integrity: '账本完整',
  action_evidence: '动作带证据',
  action_identity: '动作认得出对象',
  action_results: '终态有回执',
  belief_grounding: '信念有来源',
  self_view_grounding: '自我修订有来源',
  shadow_review: '影子可评审',
  cognition_evidence: '认知账本可读',
  consent_enforcement: '同意边界被执行',
  evidence_retraction: '撤回能传导',
  action_idempotency_outbox: '动作不重复投递',
  layer_versioning: '分层版本化',
  model_switch_behavior: '换模型不漂移',
};

export const RD_STATUS: Record<string, readonly [string, 'emerald' | 'crimson' | 'amber']> = {
  pass: ['通过', 'emerald'],
  blocked: ['阻塞', 'crimson'],
  not_observed: ['暂无样本', 'amber'],
  not_verified: ['本账无法验证', 'amber'],
  unknown: ['读不到', 'crimson'],
};

export const RD_ENGINEERING = [
  'consent_enforcement',
  'action_idempotency_outbox',
  'evidence_retraction',
  'layer_versioning',
  'model_switch_behavior',
];

export const RD_ORGANIC = [
  'action_evidence',
  'action_identity',
  'action_results',
  'belief_grounding',
  'self_view_grounding',
];

export const ENG_GATES: Record<string, string> = {
  consent_enforcement: '同意边界：拒绝/未知媒体不得放行（4 个隔离用例）',
  action_idempotency_outbox: '动作不重复投递：崩溃/重启后不重发（11 个用例）',
  evidence_retraction: '撤回能传导：撤回后所有消费方失效（3 个用例）',
  layer_versioning: '分层版本化：人格保存不产生空修订（1 个用例）',
  model_switch_behavior: '换模型不漂移：切换后认知/证据不变（1 个用例）',
};

export function qyIsDone(task: RawQingyiTask): boolean {
  return task.implementation === 'implemented' || task.implementation === 'existing';
}

export function qyIsDoable(task: RawQingyiTask): boolean {
  return !qyIsDone(task) && !(task.blocked_by && task.blocked_by.length > 0);
}

export function expressionStatus(state?: Stage3SignoffPayload | QingyiOverviewPayload['takeover'] | null): string {
  if (!state) return '纯观测（未接管）';
  if (state.active && state.source === 'emotion') {
    return state.mode === 'direct' ? '直接接管 · 实时情感' : '评审接管 · 实时情感';
  }
  if (state.active && state.source === 'neutral') {
    return '直接接管 · 中性语气';
  }
  if (state.reasons?.includes('signoff_unreadable')) {
    return '授权不可读';
  }
  const granted = ('signoff_granted' in state && state.signoff_granted) || ('granted' in state && state.granted);
  return granted ? '已授权 · 等待前置或有效状态' : '纯观测（未接管）';
}

export function formatStamp(value?: string | number | null): string {
  if (value == null || value === '') return '-';
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    const d = new Date(value * 1000);
    if (!Number.isNaN(d.getTime())) {
      const m = d.getMonth() + 1;
      const day = d.getDate();
      const hh = String(d.getHours()).padStart(2, '0');
      const mm = String(d.getMinutes()).padStart(2, '0');
      return `${m}-${day} ${hh}:${mm}`;
    }
  }
  return String(value).slice(5, 16) || String(value);
}

export function formatObserved(observed: unknown): string {
  if (observed == null) return '无读数';
  if (typeof observed !== 'object') return String(observed);
  if (Array.isArray(observed)) return observed.join('、') || '无';
  return Object.entries(observed as Record<string, unknown>)
    .map(([k, v]) => `${k}=${v && typeof v === 'object' ? JSON.stringify(v) : String(v ?? '?')}`)
    .join(' · ') || '无读数';
}
