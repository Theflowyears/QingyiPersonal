import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ChevronDown, ChevronUp, Download, Play, RefreshCw } from 'lucide-react';
import { apiFetch, getBootConfig } from '../api/client';
import { EMOTION_SHADOW_DATA, QINGYI_STAGES, QINGYI_TABS } from '../data/mockData';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';
import {
  AnnotatePane,
  CapabilitiesPane,
  ChecksPane,
  EvidencePane,
  IntervenePane,
  MemoryGraphPane,
  OrganicPane,
  ReviewPane,
  RoadmapPane,
  ShadowPane,
  TakeoverPane,
  TaskRowCard,
} from '../components/qingyi/QingyiSubPanes';
import {
  expressionStatus,
  formatStamp,
  qyIsDoable,
  qyIsDone,
  type AnnotateQueuePayload,
  type CapabilitiesPayload,
  type EvidenceIntervenePayload,
  type OrganicHistoryItem,
  type QingyiOverviewPayload,
  type RawQingyiStage,
  type RawQingyiTask,
  type ReadinessPayload,
  type Stage3SignoffPayload,
} from '../components/qingyi/qingyiUtils';

export interface QingyiPageProps {
  readonly store: ConsoleStore;
}

export const QingyiPage: React.FC<QingyiPageProps> = ({ store }) => {
  const isProd = getBootConfig().production;
  const [searchParams, setSearchParams] = useSearchParams();
  const [activeTab, setActiveTab] = useState<string>(searchParams.get('pane') || 'overview');
  const [filter, setFilter] = useState<string>('all');
  const [collapsedStages, setCollapsedStages] = useState<Record<string, boolean>>({});

  // Core overview & stage3 signoff state
  const [loadingOverview, setLoadingOverview] = useState(isProd);
  const [overview, setOverview] = useState<QingyiOverviewPayload | null>(null);
  const [signoff, setSignoff] = useState<Stage3SignoffPayload | null>(null);
  const [controlTone, setControlTone] = useState('observe_only');
  const [controlReason, setControlReason] = useState('');

  // Lazy per-tab state (fetched ONLY when that tab is activated — preserves fast initial load!)
  const [capData, setCapData] = useState<CapabilitiesPayload | null>(null);
  const [capLoading, setCapLoading] = useState(false);
  const [capEvalBusy, setCapEvalBusy] = useState(false);

  const [readiness, setReadiness] = useState<ReadinessPayload | null>(null);
  const [readinessLoading, setReadinessLoading] = useState(false);

  const [interveneData, setInterveneData] = useState<EvidenceIntervenePayload | null>(null);
  const [interveneLoading, setInterveneLoading] = useState(false);
  const [interveneBusy, setInterveneBusy] = useState(false);

  const [annotateData, setAnnotateData] = useState<AnnotateQueuePayload | null>(null);
  const [annotateLoading, setAnnotateLoading] = useState(false);
  const [annotateBusy, setAnnotateBusy] = useState(false);

  const [organicHistory, setOrganicHistory] = useState<OrganicHistoryItem[]>([]);
  const [organicLoading, setOrganicLoading] = useState(false);

  const [shadowDims, setShadowDims] = useState<
    Array<{ key: string; label: string; value: string; pct: number; tip: string }>
  >(isProd ? [] : [...EMOTION_SHADOW_DATA.dimensions]);
  const [shadowGates, setShadowGates] = useState<
    Array<{ name: string; now: string; status: string; ok: boolean }>
  >(isProd ? [] : [...EMOTION_SHADOW_DATA.calibration]);
  const [shadowSummary, setShadowSummary] = useState<string>(
    isProd ? '切换至此面板时实时读取情感影子状态…' : EMOTION_SHADOW_DATA.summary,
  );

  // Preflight job runner polling
  const [runningProfile, setRunningProfile] = useState<'evidence' | 'isolated' | null>(null);
  const pollTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const pane = searchParams.get('pane');
    if (pane) setActiveTab(pane);
  }, [searchParams]);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current != null) window.clearTimeout(pollTimerRef.current);
    };
  }, []);

  const loadOverview = useCallback(async () => {
    if (!store.backendLive) {
      setLoadingOverview(false);
      return;
    }
    setLoadingOverview(true);
    try {
      const [ovRes, s3Res] = await Promise.allSettled([
        apiFetch<QingyiOverviewPayload>('/admin/api/bot/qingyi/overview'),
        apiFetch<Stage3SignoffPayload>('/admin/api/bot/qingyi/stage3-signoff'),
      ]);
      if (ovRes.status === 'fulfilled' && ovRes.value) {
        setOverview(ovRes.value);
      }
      if (s3Res.status === 'fulfilled' && s3Res.value) {
        setSignoff(s3Res.value);
        const active = Boolean(s3Res.value.active || s3Res.value.signoff_granted);
        store.setEmotionAuthorized(active);
        setControlTone(active ? (s3Res.value.mode === 'direct' ? 'full_shadow' : 'gentle_bias') : 'observe_only');
      }
    } finally {
      setLoadingOverview(false);
    }
  }, [store.backendLive]);

  const loadShadow = useCallback(async () => {
    if (!store.backendLive) return;
    try {
      const sh = await apiFetch<{
        calibration?: string;
        state?: { valence?: number; arousal?: number; control?: number; attention?: number };
        calibration_detail?: { checks?: Array<{ label?: string; key?: string; now?: string; status?: string; ok?: boolean }> };
      }>('/admin/api/bot/emotion-shadow');
      if (sh?.state) {
        const v = Number(sh.state.valence ?? 0);
        const a = Number(sh.state.arousal ?? 0.3);
        const c = Number(sh.state.control ?? 0.7);
        const att = Number(sh.state.attention ?? 0.5);
        setShadowDims([
          { key: 'VALENCE', label: '效价（积极度）', value: `${v >= 0 ? '+' : ''}${v.toFixed(2)}`, pct: Math.round(((v + 1) / 2) * 100), tip: '范围 -1.0 至 +1.0' },
          { key: 'AROUSAL', label: '唤醒度（活跃度）', value: a.toFixed(2), pct: Math.round(Math.max(0, Math.min(1, a)) * 100), tip: '对话节奏活跃程度' },
          { key: 'CONTROL', label: '掌控感（稳定度）', value: c.toFixed(2), pct: Math.round(Math.max(0, Math.min(1, c)) * 100), tip: '主体一致性与抗干扰能力' },
          { key: 'ATTENTION', label: '关注焦点', value: att.toFixed(2), pct: Math.round(Math.max(0, Math.min(1, att)) * 100), tip: '当前聚焦度' },
        ]);
      }
      setShadowSummary(`实时校准状态：${sh?.calibration || 'collecting'}。影子模块仅静默观测与归档。`);
      if (Array.isArray(sh?.calibration_detail?.checks)) {
        setShadowGates(
          sh.calibration_detail.checks.map((ck) => ({
            name: ck.label || ck.key || '校验门',
            now: ck.now || '-',
            status: (ck.status || (ck.ok ? 'PASS' : 'WAIT')).toUpperCase(),
            ok: Boolean(ck.ok),
          })),
        );
      }
    } catch {
      setShadowSummary('情感影子读数暂时不可用');
    }
  }, [store.backendLive]);

  const loadCapabilities = useCallback(async () => {
    if (!store.backendLive) return;
    setCapLoading(true);
    try {
      const res = await apiFetch<CapabilitiesPayload>('/admin/api/bot/qingyi/capabilities');
      setCapData(res);
    } catch {
      store.pushToast('能力账本读取失败', 'err');
    } finally {
      setCapLoading(false);
    }
  }, [store.backendLive]);

  const loadReadiness = useCallback(async () => {
    if (!store.backendLive) return;
    setReadinessLoading(true);
    try {
      const res = await apiFetch<ReadinessPayload>('/admin/api/bot/readiness');
      setReadiness(res);
    } catch (e) {
      store.pushToast(e instanceof Error ? e.message : '准入账本读取失败', 'err');
    } finally {
      setReadinessLoading(false);
    }
  }, [store.backendLive]);

  const loadIntervene = useCallback(async () => {
    if (!store.backendLive) return;
    setInterveneLoading(true);
    try {
      const res = await apiFetch<EvidenceIntervenePayload>('/admin/api/bot/qingyi/evidence-intervene');
      setInterveneData(res);
    } catch {
      store.pushToast('证据介入清单读取失败', 'err');
    } finally {
      setInterveneLoading(false);
    }
  }, [store.backendLive]);

  const loadAnnotate = useCallback(async () => {
    if (!store.backendLive) return;
    setAnnotateLoading(true);
    try {
      const res = await apiFetch<AnnotateQueuePayload>('/admin/api/bot/annotate/queue');
      setAnnotateData(res);
    } catch {
      store.pushToast('标注队列读取失败', 'err');
    } finally {
      setAnnotateLoading(false);
    }
  }, [store.backendLive]);

  const loadOrganic = useCallback(async () => {
    if (!store.backendLive) return;
    setOrganicLoading(true);
    try {
      const res = await apiFetch<{ history?: OrganicHistoryItem[] }>('/admin/api/bot/qingyi/organic');
      setOrganicHistory(Array.isArray(res?.history) ? res.history : []);
    } catch {
      store.pushToast('自然样本历史读取失败', 'err');
    } finally {
      setOrganicLoading(false);
    }
  }, [store.backendLive]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  // Lazy-fetch active sub-pane data only when visited (keeps /qingyi initial open instant!)
  useEffect(() => {
    if (!store.backendLive) return;
    if (activeTab === 'shadow' && shadowDims.length === 0) void loadShadow();
    else if (activeTab === 'capabilities' && !capData) void loadCapabilities();
    else if (activeTab === 'evidence' && !readiness) void loadReadiness();
    else if (activeTab === 'takeover' && !readiness) void loadReadiness();
    else if (activeTab === 'intervene' && !interveneData) void loadIntervene();
    else if (activeTab === 'annotate' && !annotateData) void loadAnnotate();
    else if (activeTab === 'organic' && organicHistory.length === 0) void loadOrganic();
  }, [
    activeTab,
    annotateData,
    capData,
    interveneData,
    loadAnnotate,
    loadCapabilities,
    loadIntervene,
    loadOrganic,
    loadReadiness,
    loadShadow,
    organicHistory.length,
    readiness,
    shadowDims.length,
    store.backendLive,
  ]);

  const selectTab = (tab: string) => {
    setActiveTab(tab);
    setSearchParams({ pane: tab });
  };

  const pollPreflight = useCallback(
    (runId: string) => {
      if (pollTimerRef.current != null) window.clearTimeout(pollTimerRef.current);
      const step = async () => {
        try {
          const d = await apiFetch<{ job?: { state?: string; error?: string }; report?: unknown }>(
            `/admin/api/bot/qingyi/preflight/${encodeURIComponent(runId)}`,
          );
          const st = d?.job?.state || '';
          if (['pass', 'blocked', 'unknown', 'error', 'timed_out', 'interrupted'].includes(st)) {
            setRunningProfile(null);
            store.pushToast(`检测完成（${st}）`, st === 'pass' ? 'ok' : 'info');
            void loadOverview();
            return;
          }
          pollTimerRef.current = window.setTimeout(() => void step(), 2000);
        } catch {
          setRunningProfile(null);
        }
      };
      pollTimerRef.current = window.setTimeout(() => void step(), 1200);
    },
    [loadOverview],
  );

  const runPreflight = async (profile: 'evidence' | 'isolated' = 'evidence') => {
    if (!store.backendLive) {
      store.pushToast('本地预览模式无后端检测作业', 'info');
      return;
    }
    setRunningProfile(profile);
    try {
      const res = await apiFetch<{ run_id?: string; existing_run_id?: string; state?: string }>(
        '/admin/api/bot/qingyi/preflight',
        { method: 'POST', body: { profile }, csrf: true },
      );
      const runId = res.run_id || res.existing_run_id || '';
      store.addOperation('Qingyi', `触发只读前置检测 (${profile}: ${res.state || 'queued'})`, 'OK');
      store.pushToast(profile === 'isolated' ? '5 项隔离验证已启动（约 30-60s）' : '只读前置检测已启动', 'ok');
      if (runId) pollPreflight(runId);
      else setRunningProfile(null);
    } catch (e) {
      setRunningProfile(null);
      store.pushToast(e instanceof Error ? e.message : '启动检测失败', 'err');
    }
  };

  const handleDecide = async (taskId: string, decision: 'approve' | 'reject') => {
    if (!store.backendLive) return;
    try {
      const res = await apiFetch<{ ok?: boolean; message?: string }>('/admin/api/bot/qingyi/decision', {
        method: 'POST',
        body: { task_id: taskId, decision, note: '控制台人工签核' },
        csrf: true,
      });
      store.pushToast(res?.message || `${taskId} 已${decision === 'approve' ? '批准' : '否决'}`, 'ok');
      await loadOverview();
    } catch (e) {
      store.pushToast(e instanceof Error ? e.message : '签核保存失败', 'err');
    }
  };

  const handleSaveSignoff = async (granted: boolean, mode: 'reviewed' | 'direct') => {
    if (!store.backendLive) {
      store.setEmotionAuthorized(granted);
      store.pushToast(granted ? '情感控制授权已保存' : '已撤回授权', 'ok');
      return;
    }
    try {
      await apiFetch('/admin/api/bot/qingyi/stage3-signoff', {
        method: 'POST',
        body: { granted, mode, note: controlReason },
        csrf: true,
      });
      store.setEmotionAuthorized(granted);
      store.addOperation('EmotionControl', granted ? `授权情感表达 (${mode})` : '撤回情感授权，恢复纯观测', 'OK');
      store.pushToast(granted ? '情感控制授权已写入审计账本' : '已立即撤回授权，恢复纯观测模式', 'ok');
      await loadOverview();
    } catch (e) {
      store.pushToast(e instanceof Error ? e.message : '更新授权失败', 'err');
    }
  };

  // Authoritative merged stages & tasks (matching console.js: current_progress supersedes stale report)
  const rawStages: RawQingyiStage[] =
    overview?.current_progress?.stages ||
    overview?.stages ||
    overview?.report?.stages ||
    (isProd
      ? []
      : QINGYI_STAGES.map((s) => ({ id: s.id, name: s.title, purpose: s.note })));
  const rawTasks: RawQingyiTask[] =
    overview?.current_progress?.tasks ||
    overview?.tasks ||
    overview?.report?.tasks ||
    (isProd
      ? []
      : QINGYI_STAGES.flatMap((s) =>
          s.tasks.map((t) => ({
            id: t.id,
            title: t.title,
            stage: s.id,
            implementation: t.status === 'pass' ? 'implemented' : 'planned',
            engineering: t.status === 'pass' ? 'pass' : 'not_verified',
            organic: t.status === 'pass' ? 'pass' : 'not_observed',
            authorization: t.status === 'manual' ? 'manual_review' : 'not_required',
          })),
        ));
  const approvals = overview?.approvals || {};
  const planNext = overview?.next;

  // Dynamic Real Progress Metrics (Screenshot 4 fix: zero hardcoded stages or 88%!)
  const totalTasks = rawTasks.length;
  const implDone = rawTasks.filter(qyIsDone).length;
  const organicApplicable = rawTasks.filter((t) => t.organic && t.organic !== 'not_required' && t.organic !== 'not_applicable');
  const organicPass = organicApplicable.filter((t) => t.organic === 'pass').length;
  const organicPct = organicApplicable.length > 0 ? Math.round((organicPass * 100) / organicApplicable.length) : 0;
  const activeStage =
    rawStages.find((st) => {
      const list = rawTasks.filter((t) => t.stage === st.id);
      return list.length > 0 && list.some((t) => !t.release_ready && t.organic !== 'pass');
    }) || rawStages[0];

  const reportChecks = overview?.report?.checks || [];
  const preflightTotal = reportChecks.length;
  const preflightPass = reportChecks.filter((c) => c.status === 'pass').length;
  const latestRunId = overview?.latest_job?.run_id || overview?.report?.run_id || '';

  const doableIds = planNext?.at
    ? planNext.doable || []
    : rawTasks.filter(qyIsDoable).map((t) => t.id);
  const approvalIds = planNext?.at
    ? planNext.approval || []
    : rawTasks.filter((t) => t.manual_review || t.authorization === 'manual_review').map((t) => t.id);

  const stageTitle = loadingOverview && totalTasks === 0
    ? '同步实时目录中…'
    : totalTasks === 0
    ? 'Stage 0 · 尚未积累数据'
    : organicPass === organicApplicable.length && organicApplicable.length > 0
    ? '全阶段已达成'
    : activeStage?.name || '阶段推进中';
  const stageSub = loadingOverview && totalTasks === 0
    ? '读取推进账本与真实快照'
    : totalTasks === 0
    ? '开发 0/0 · 自然证据 0% · 等待首轮运行'
    : `开发 ${implDone}/${totalTasks} · 自然证据 ${organicPass}/${organicApplicable.length} (${organicPct}%)`;

  const matchesFilter = (t: RawQingyiTask): boolean => {
    if (filter === 'all') return true;
    if (filter === 'tonight') return doableIds.includes(t.id);
    if (filter === 'done') return qyIsDone(t);
    if (filter === 'organic') return t.organic === 'not_observed';
    if (filter === 'manual') return approvalIds.includes(t.id);
    if (filter === 'blocked') {
      return t.engineering === 'blocked' || t.organic === 'blocked' || Boolean(t.blocked_by && t.blocked_by.length);
    }
    return true;
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="SEC-02"
        enTitle="Continuum"
        variant="halo"
        title="清漪推进与情感账本"
        subtitle="查看经历、记忆与情感的阶段验收，管理聊天中的情感表达授权与真实证据账本。"
        right={
          <>
            <button
              type="button"
              disabled={Boolean(runningProfile)}
              onClick={() => void runPreflight('evidence')}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright transition-colors disabled:opacity-60"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{runningProfile ? '检测运行中…' : '运行前置检测'}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                void loadOverview();
                store.pushToast('已刷新阶段验收状态', 'ok');
              }}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>刷新状态</span>
            </button>
            <button
              type="button"
              onClick={() => {
                if (store.backendLive && latestRunId) {
                  window.location.href = `/admin/api/bot/qingyi/preflight/${encodeURIComponent(latestRunId)}/download`;
                } else {
                  store.pushToast('请先运行一次前置检测以生成可下载报告', 'info');
                }
              }}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink-secondary hover:border-primary hover:text-primary"
            >
              <Download className="w-3.5 h-3.5" />
              <span>下载脱敏报告</span>
            </button>
          </>
        }
      />

      {/* Top 4 Real Dynamic Progress Cards (Zero Hardcoded Percent/Stage) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
        <div className="relative overflow-hidden rounded-md klein-monolith text-on-primary p-4 shadow-monolith flex flex-col justify-between">
          <svg aria-hidden="true" viewBox="0 0 140 90" fill="none" className="pointer-events-none absolute -right-3 -bottom-3 w-28 h-20 text-on-primary/25">
            <ellipse cx="90" cy="55" rx="52" ry="20" transform="rotate(-22 90 55)" stroke="currentColor" strokeWidth="1" />
            <circle cx="90" cy="55" r="24" stroke="currentColor" strokeWidth="0.9" strokeDasharray="3 3" />
          </svg>
          <div className="font-mono text-[10px] tracking-[0.14em] text-on-primary/80">01 // CURRENT STAGE</div>
          <div className="text-lg font-bold mt-1.5 relative z-10">{stageTitle}</div>
          <div className="text-xs text-on-primary/85 mt-1 relative z-10">{stageSub}</div>
        </div>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">02 // PREFLIGHT GATES</div>
          <div className="font-mono text-lg font-bold text-ink dark:text-surface-lowest mt-1.5">
            {preflightTotal > 0 ? `${preflightPass} / ${preflightTotal} 通过` : '尚未运行检测'}
          </div>
          <div className="text-xs text-ink-muted mt-1 truncate">
            {overview?.report
              ? `${overview.report_source === 'round' ? '本轮巡检' : '上次作业'} · ${overview.report.scope_status || '-'} · ${formatStamp(overview.report.checked_at)}`
              : '只读校验 · 点击上方运行检测'}
          </div>
        </ChamferCard>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">03 // NEXT READY</div>
          <div className="text-lg font-bold text-ink dark:text-surface-lowest mt-1.5">
            {doableIds.length} 项当前可推进
          </div>
          <div className="text-xs text-ink-muted mt-1 truncate">
            {doableIds.length ? doableIds.slice(0, 4).join('、') : '暂无待开发项'} · 待审批 {approvalIds.length} 项
          </div>
        </ChamferCard>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">04 // REPLY TONE</div>
          <div className="text-lg font-bold text-emerald mt-1.5">
            {expressionStatus(signoff || overview?.takeover)}
          </div>
          <div className="text-xs text-ink-muted mt-1 truncate">
            {signoff?.signoff?.at ? `授权于 ${formatStamp(signoff.signoff.at)} · 可随时撤回` : '可在「情感控制」中授权或撤回'}
          </div>
        </ChamferCard>
      </div>

      {/* 2-Column Workspace: Left 12-Panel Rail + Right Active Panel */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <ChamferCard className="lg:col-span-3 p-3 lg:sticky lg:top-20">
          <div className="space-y-4">
            {QINGYI_TABS.map((grp) => (
              <div key={grp.group}>
                <div className="font-mono text-[10px] font-bold tracking-[0.14em] text-ink-muted px-2.5 mb-1.5">
                  {grp.group}
                </div>
                <div className="flex flex-wrap lg:flex-col gap-1">
                  {grp.items.map((item) => {
                    const on = activeTab === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => selectTab(item.id)}
                        className={`text-left px-3 py-2 rounded-sm text-xs font-semibold transition-colors whitespace-nowrap ${
                          on
                            ? 'bg-primary text-on-primary shadow-sm'
                            : 'text-ink-secondary dark:text-outline-soft hover:bg-surface-low dark:hover:bg-obsidian'
                        }`}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </ChamferCard>

        <div className="lg:col-span-9 space-y-4 min-w-0">
          {activeTab === 'overview' && (
            <div className="space-y-4">
              {overview?.current_progress?.stale_reasons?.length ? (
                <div className="px-4 py-2.5 rounded-sm bg-amber-soft/70 border border-amber/40 text-xs text-ink dark:text-surface-lowest font-mono">
                  报告身份已更新（{overview.current_progress.stale_reasons.join('、')}），下方已自动按当前实时目录重算进度。
                </div>
              ) : null}
              <div className="flex flex-wrap items-center gap-2">
                {[
                  ['all', '全部'],
                  ['tonight', '当前可做'],
                  ['done', '已完成'],
                  ['organic', '待自然样本'],
                  ['manual', '待批准'],
                  ['blocked', '阻塞'],
                ].map(([val, lab]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => setFilter(val)}
                    className={`px-3 py-1 rounded-sm font-mono text-xs font-semibold border transition-colors ${
                      filter === val
                        ? 'bg-obsidian text-on-primary border-obsidian dark:bg-primary dark:border-primary'
                        : 'bg-surface-lowest dark:bg-obsidian-soft border-outline-soft dark:border-outline/40 text-ink-secondary hover:border-primary'
                    }`}
                  >
                    {lab}
                  </button>
                ))}
              </div>

              {loadingOverview && rawStages.length === 0 ? (
                <ChamferCard className="p-8 text-center font-mono text-xs text-ink-muted">
                  正在加载阶段验收任务清单…
                </ChamferCard>
              ) : (
                rawStages.map((st) => {
                  const stageTasks = rawTasks.filter((t) => t.stage === st.id && matchesFilter(t));
                  if (stageTasks.length === 0 && filter !== 'all') return null;
                  const isCollapsed = Boolean(collapsedStages[st.id]);
                  const devPassed = stageTasks.filter(qyIsDone).length;
                  const engPassed = stageTasks.filter((t) => t.engineering === 'pass').length;
                  const orgPassed = stageTasks.filter((t) => t.organic === 'pass').length;
                  return (
                    <ChamferCard key={st.id} crosshair className="p-5">
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                        <div className="flex items-center gap-2.5">
                          <EditorialTag label={st.id.toUpperCase()} accent="primary" />
                          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                            {st.name || st.id}
                          </h3>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[11px] text-ink-muted">
                            开发 {devPassed}/{stageTasks.length} · 工程 {engPassed}/{stageTasks.length} · 自然 {orgPassed}/{stageTasks.length}
                          </span>
                          <button
                            type="button"
                            onClick={() => setCollapsedStages((prev) => ({ ...prev, [st.id]: !prev[st.id] }))}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm border border-outline-soft dark:border-outline/40 text-[11px] font-semibold text-ink-secondary hover:border-primary"
                          >
                            {isCollapsed ? <ChevronDown className="w-3 h-3" /> : <ChevronUp className="w-3 h-3" />}
                            <span>{isCollapsed ? '展开' : '折叠'}</span>
                          </button>
                        </div>
                      </div>
                      {st.purpose ? (
                        <p className="text-xs text-ink-secondary dark:text-outline-soft mb-3">{st.purpose}</p>
                      ) : null}
                      {!isCollapsed ? (
                        <div className="space-y-2 max-h-[340px] overflow-y-auto pr-1">
                          {stageTasks.length === 0 ? (
                            <div className="py-4 text-center font-mono text-xs text-ink-muted bg-surface-low/60 dark:bg-obsidian rounded-sm">
                              当前筛选下无条目
                            </div>
                          ) : (
                            stageTasks.map((task) => (
                              <TaskRowCard
                                key={task.id}
                                task={task}
                                approval={approvals[task.id]}
                                canDecide={Boolean(planNext?.at && approvalIds.includes(task.id))}
                                onDecide={(id, dec) => void handleDecide(id, dec)}
                              />
                            ))
                          )}
                        </div>
                      ) : null}
                    </ChamferCard>
                  );
                })
              )}
            </div>
          )}

          {activeTab === 'checks' && (
            <ChecksPane
              overview={overview}
              runningProfile={runningProfile}
              onRunPreflight={(profile) => void runPreflight(profile)}
            />
          )}

          {activeTab === 'roadmap' && (
            <RoadmapPane stages={rawStages} tasks={rawTasks} approvals={approvals} />
          )}

          {activeTab === 'capabilities' && (
            <CapabilitiesPane
              data={capData}
              loading={capLoading}
              evalBusy={capEvalBusy}
              onRefresh={() => void loadCapabilities()}
              onEvaluate={() => {
                setCapEvalBusy(true);
                void apiFetch<{ evaluation?: { passed?: number; total?: number } }>(
                  '/admin/api/bot/qingyi/capabilities/evaluate',
                  { method: 'POST', body: {}, csrf: true },
                )
                  .then((res) => {
                    store.pushToast(
                      `隔离回放完成：${res.evaluation?.passed ?? 0}/${res.evaluation?.total ?? 0}`,
                      'ok',
                    );
                    void loadCapabilities();
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '回放失败', 'err'))
                  .finally(() => setCapEvalBusy(false));
              }}
            />
          )}

          {activeTab === 'memory' && (
            <MemoryGraphPane tasks={rawTasks} approvals={approvals} />
          )}

          {activeTab === 'shadow' && (
            <ShadowPane dims={shadowDims} gates={shadowGates} summary={shadowSummary} />
          )}

          {activeTab === 'evidence' && (
            <EvidencePane
              readiness={readiness}
              loading={readinessLoading}
              onRefresh={() => void loadReadiness()}
            />
          )}

          {activeTab === 'intervene' && (
            <IntervenePane
              data={interveneData}
              loading={interveneLoading}
              busy={interveneBusy}
              onRefresh={() => void loadIntervene()}
              onRunConsolidation={(mode) => {
                setInterveneBusy(true);
                void apiFetch('/admin/api/bot/qingyi/run-consolidation', {
                  method: 'POST',
                  body: { mode },
                  csrf: true,
                })
                  .then(() => {
                    store.pushToast(`已提交后台${mode === 'new' ? '新对话整理' : '近14天历史回顾'}，请稍后刷新查看`, 'ok');
                    window.setTimeout(() => void loadIntervene(), 3500);
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '提交失败', 'err'))
                  .finally(() => setInterveneBusy(false));
              }}
              onRepairAction={(actionId) => {
                setInterveneBusy(true);
                void apiFetch<{ ok?: boolean; message?: string }>('/admin/api/bot/qingyi/repair-action', {
                  method: 'POST',
                  body: { action_id: actionId },
                  csrf: true,
                })
                  .then((res) => {
                    store.pushToast(res?.message || (res?.ok ? '已补挂真实来源' : '未匹配到真实来源'), res?.ok ? 'ok' : 'info');
                    void loadIntervene();
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '补挂失败', 'err'))
                  .finally(() => setInterveneBusy(false));
              }}
            />
          )}

          {activeTab === 'takeover' && (
            <TakeoverPane
              signoff={signoff}
              readiness={readiness}
              controlTone={controlTone}
              controlReason={controlReason}
              onChangeTone={setControlTone}
              onChangeReason={setControlReason}
              onSave={(granted, mode) => void handleSaveSignoff(granted, mode)}
            />
          )}

          {activeTab === 'review' && (
            <ReviewPane
              tasks={rawTasks}
              approvals={approvals}
              onDecide={(id, dec) => void handleDecide(id, dec)}
            />
          )}

          {activeTab === 'annotate' && (
            <AnnotatePane
              data={annotateData}
              loading={annotateLoading}
              busy={annotateBusy}
              onRefresh={() => void loadAnnotate()}
              onAutolink={() => {
                setAnnotateBusy(true);
                void apiFetch<{ linked?: number }>('/admin/api/bot/annotate/autolink', {
                  method: 'POST',
                  body: { limit: 100 },
                  csrf: true,
                })
                  .then((res) => {
                    store.pushToast(`自动绑定 ${res.linked ?? 0} 条（仅逐字可定位）`, 'ok');
                    void loadAnnotate();
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '自动绑定失败', 'err'))
                  .finally(() => setAnnotateBusy(false));
              }}
              onSubmit={(sample, eventIds, note) => {
                if (eventIds.length === 0) {
                  store.pushToast('请先勾选至少一个候选来源事件', 'info');
                  return;
                }
                setAnnotateBusy(true);
                void apiFetch('/admin/api/bot/annotate/submit', {
                  method: 'POST',
                  body: { store: sample.store, id: sample.id, group_id: sample.group_id || null, event_ids: eventIds, note },
                  csrf: true,
                })
                  .then(() => {
                    store.pushToast('已绑定来源事件', 'ok');
                    void loadAnnotate();
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '绑定失败', 'err'))
                  .finally(() => setAnnotateBusy(false));
              }}
              onConfirm={(sample, note) => {
                setAnnotateBusy(true);
                void apiFetch('/admin/api/bot/annotate/confirm', {
                  method: 'POST',
                  body: { store: sample.store, id: sample.id, group_id: sample.group_id || null, note },
                  csrf: true,
                })
                  .then(() => {
                    store.pushToast('已确认保留记忆条目', 'ok');
                    void loadAnnotate();
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '操作失败', 'err'))
                  .finally(() => setAnnotateBusy(false));
              }}
              onDelete={(sample) => {
                if (!window.confirm(`确定删除这条记忆？\n${sample.text}\n删除后不可恢复。`)) return;
                setAnnotateBusy(true);
                void apiFetch('/admin/api/bot/annotate/delete', {
                  method: 'POST',
                  body: { store: sample.store, id: sample.id, group_id: sample.group_id || null },
                  csrf: true,
                })
                  .then(() => {
                    store.pushToast('已删除该条记忆', 'ok');
                    void loadAnnotate();
                  })
                  .catch((e) => store.pushToast(e instanceof Error ? e.message : '删除失败', 'err'))
                  .finally(() => setAnnotateBusy(false));
              }}
            />
          )}

          {activeTab === 'organic' && (
            <OrganicPane
              history={organicHistory}
              loading={organicLoading}
              onRefresh={() => void loadOrganic()}
            />
          )}
        </div>
      </div>
    </div>
  );
};
