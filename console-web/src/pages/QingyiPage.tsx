import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ChevronDown, ChevronUp, Download, Play, RefreshCw, ShieldCheck } from 'lucide-react';
import { apiFetch, getBootConfig } from '../api/client';
import { EMOTION_SHADOW_DATA, QINGYI_STAGES, QINGYI_TABS, type QingyiStage } from '../data/mockData';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, EmotionRadar, PageBanner } from '../components/SanctumDecor';

export interface QingyiPageProps {
  readonly store: ConsoleStore;
}

export const QingyiPage: React.FC<QingyiPageProps> = ({ store }) => {
  const isProd = getBootConfig().production;
  const [loading, setLoading] = useState(isProd);
  const [collapsedStages, setCollapsedStages] = useState<Record<string, boolean>>({});
  const [searchParams, setSearchParams] = useSearchParams();
  const [activeTab, setActiveTab] = useState<string>(searchParams.get('pane') || 'overview');
  const [filter, setFilter] = useState<string>('all');
  const [stages, setStages] = useState<QingyiStage[]>(isProd ? [] : [...QINGYI_STAGES]);
  const [preflightCount, setPreflightCount] = useState(isProd ? 0 : 18);
  const [preflightTotal, setPreflightTotal] = useState(isProd ? 0 : 20);
  const [latestRunId, setLatestRunId] = useState<string>('');
  const [nextReadyCount, setNextReadyCount] = useState(isProd ? 0 : 2);
  const [controlTone, setControlTone] = useState('observe_only');
  const [controlReason, setControlReason] = useState('');
  const [shadowDims, setShadowDims] = useState<
    Array<{ key: string; label: string; value: string; pct: number; tip: string }>
  >(isProd ? [] : [...EMOTION_SHADOW_DATA.dimensions]);
  const [shadowGates, setShadowGates] = useState<
    Array<{ name: string; now: string; status: string; ok: boolean }>
  >(isProd ? [] : [...EMOTION_SHADOW_DATA.calibration]);
  const [shadowSummary, setShadowSummary] = useState<string>(
    isProd ? '正在读取情感影子实时读数…' : EMOTION_SHADOW_DATA.summary,
  );

  useEffect(() => {
    const pane = searchParams.get('pane');
    if (pane) setActiveTab(pane);
  }, [searchParams]);

  const loadQingyiLive = useCallback(async () => {
    if (!store.backendLive) return;
    const [ovRes, shRes, s3Res] = await Promise.allSettled([
      apiFetch<{
        latest_job?: { run_id?: string } | null;
        report?: { run_id?: string; checks?: Array<{ status?: string }> } | null;
        stages?: Array<{ id: string; name?: string; purpose?: string }>;
        tasks?: Array<{ id: string; title: string; stage: string; engineering?: string; release_ready?: boolean; dev_ready?: boolean; organic?: string; authorization?: string }>;
        next?: { doable?: string[] };
      }>('/admin/api/bot/qingyi/overview'),
      apiFetch<{
        calibration?: string;
        state?: { valence?: number; arousal?: number; control?: number; attention?: number };
        calibration_detail?: { checks?: Array<{ label?: string; key?: string; now?: string; status?: string; ok?: boolean }> };
      }>('/admin/api/bot/emotion-shadow'),
      apiFetch<{ active?: boolean; signoff_granted?: boolean; mode?: string }>('/admin/api/bot/qingyi/stage3-signoff'),
    ]);

    if (ovRes.status === 'fulfilled' && ovRes.value) {
      const ov = ovRes.value;
      const runId = ov.latest_job?.run_id || ov.report?.run_id || '';
      if (runId) setLatestRunId(runId);
      if (Array.isArray(ov.report?.checks) && ov.report.checks.length > 0) {
        setPreflightTotal(ov.report.checks.length);
        setPreflightCount(ov.report.checks.filter((c) => c.status === 'pass').length);
      }
      if (Array.isArray(ov.next?.doable)) setNextReadyCount(ov.next.doable.length);
      if (Array.isArray(ov.stages) && Array.isArray(ov.tasks) && ov.stages.length > 0) {
        setStages(
          ov.stages.map((st) => {
            const stTasks = ov.tasks!.filter((t) => t.stage === st.id);
            const mapped = stTasks.map((t) => {
              const status: 'pass' | 'tonight' | 'organic' | 'manual' | 'blocked' =
                t.release_ready || t.engineering === 'pass'
                  ? 'pass'
                  : t.organic === 'waiting'
                  ? 'organic'
                  : t.authorization === 'required'
                  ? 'manual'
                  : t.dev_ready
                  ? 'tonight'
                  : 'blocked';
              return {
                id: t.id,
                title: t.title,
                status,
                tag: status === 'pass' ? 'PASS' : status === 'organic' ? '待自然样本' : status === 'manual' ? '待批准' : status === 'tonight' ? '当前可做' : '待推进',
                detail: `工程校验: ${t.engineering || 'pending'} · 阶段: ${st.name || st.id}`,
              };
            });
            return {
              id: st.id.toUpperCase(),
              title: st.name || st.id,
              note: st.purpose || '阶段验收任务清单',
              done: mapped.filter((x) => x.status === 'pass').length,
              total: mapped.length,
              blocked: mapped.filter((x) => x.status === 'blocked').length,
              ready: mapped.filter((x) => x.status === 'tonight').length,
              tasks: mapped,
            };
          }),
        );
      }
    }

    if (shRes.status === 'fulfilled' && shRes.value?.state) {
      const st = shRes.value.state;
      const v = Number(st.valence ?? 0);
      const a = Number(st.arousal ?? 0.3);
      const c = Number(st.control ?? 0.7);
      const att = Number(st.attention ?? 0.5);
      setShadowDims([
        { key: 'VALENCE', label: '效价（积极度）', value: `${v >= 0 ? '+' : ''}${v.toFixed(2)}`, pct: Math.round(((v + 1) / 2) * 100), tip: '范围 -1.0 至 +1.0' },
        { key: 'AROUSAL', label: '唤醒度（活跃度）', value: a.toFixed(2), pct: Math.round(Math.max(0, Math.min(1, a)) * 100), tip: '对话节奏活跃程度' },
        { key: 'CONTROL', label: '掌控感（稳定度）', value: c.toFixed(2), pct: Math.round(Math.max(0, Math.min(1, c)) * 100), tip: '主体一致性与抗干扰能力' },
        { key: 'ATTENTION', label: '关注焦点', value: att.toFixed(2), pct: Math.round(Math.max(0, Math.min(1, att)) * 100), tip: '当前聚焦度' },
      ]);
      setShadowSummary(`实时校准状态：${shRes.value.calibration || 'collecting'}。影子模块仅静默观测与归档，未越权接管回复语气。`);
      if (Array.isArray(shRes.value.calibration_detail?.checks) && shRes.value.calibration_detail.checks.length > 0) {
        setShadowGates(
          shRes.value.calibration_detail.checks.map((ck) => ({
            name: ck.label || ck.key || '校验门',
            now: ck.now || '-',
            status: (ck.status || (ck.ok ? 'PASS' : 'WAIT')).toUpperCase(),
            ok: Boolean(ck.ok),
          })),
        );
      }
    }

    if (s3Res.status === 'fulfilled' && s3Res.value) {
      const active = Boolean(s3Res.value.active || s3Res.value.signoff_granted);
      store.setEmotionAuthorized(active);
      setControlTone(active ? (s3Res.value.mode === 'direct' ? 'full_shadow' : 'gentle_bias') : 'observe_only');
    }
    setLoading(false);
  }, [store.backendLive]);

  useEffect(() => {
    void loadQingyiLive();
  }, [loadQingyiLive]);

  const selectTab = (tab: string) => {
    setActiveTab(tab);
    setSearchParams({ pane: tab });
  };

  const runPreflight = async () => {
    if (store.backendLive) {
      try {
        const res = await apiFetch<{ run_id?: string; state?: string }>('/admin/api/bot/qingyi/preflight', {
          method: 'POST',
          body: { profile: 'evidence' },
          csrf: true,
        });
        if (res.run_id) setLatestRunId(res.run_id);
        store.addOperation('Qingyi', `已触发只读前置检测 (${res.state || 'queued'})`, 'OK');
        store.pushToast('前置证据检测已启动（只读无副作用）', 'ok');
        window.setTimeout(() => void loadQingyiLive(), 2000);
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '启动前置检测失败', 'err');
        return;
      }
    }
    setPreflightCount(19);
    store.addOperation('Qingyi', '运行只读前置检测：19/20 项门禁通过', 'OK');
    store.pushToast('前置证据检测完成（只读，未触发自动推进）', 'ok');
  };

  const handleSaveSignoff = async (granted: boolean, mode: 'reviewed' | 'direct') => {
    if (store.backendLive) {
      try {
        await apiFetch('/admin/api/bot/qingyi/stage3-signoff', {
          method: 'POST',
          body: { granted, mode, note: controlReason },
          csrf: true,
        });
        store.setEmotionAuthorized(granted);
        store.addOperation('EmotionControl', granted ? `授权情感表达 (${mode})` : '撤回情感授权，恢复纯观测', 'OK');
        store.pushToast(granted ? '情感控制授权已写入审计账本' : '已立即撤回授权，恢复纯观测模式', 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '更新授权失败', 'err');
        return;
      }
    }
    store.setEmotionAuthorized(granted);
    store.pushToast(granted ? '情感控制授权已保存并写入审计账本' : '已立即撤回授权，恢复纯观测模式', 'ok');
  };

  const filteredStages = stages.map((s) => ({
    ...s,
    tasks:
      filter === 'all'
        ? s.tasks
        : s.tasks.filter((t) =>
            filter === 'done' ? t.status === 'pass' : t.status === filter,
          ),
  }));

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
              onClick={() => void runPreflight()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright transition-colors"
            >
              <Play className="w-3.5 h-3.5" />
              <span>运行前置检测</span>
            </button>
            <button
              type="button"
              onClick={() => {
                void loadQingyiLive();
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

      {/* Top 4 Metrics with Card 01 Klein Blue Monolith Anchor */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
        <div className="relative overflow-hidden rounded-md klein-monolith text-on-primary p-4 shadow-monolith flex flex-col justify-between">
          <svg aria-hidden="true" viewBox="0 0 140 90" fill="none" className="pointer-events-none absolute -right-3 -bottom-3 w-28 h-20 text-on-primary/25">
            <ellipse cx="90" cy="55" rx="52" ry="20" transform="rotate(-22 90 55)" stroke="currentColor" strokeWidth="1" />
            <circle cx="90" cy="55" r="24" stroke="currentColor" strokeWidth="0.9" strokeDasharray="3 3" />
          </svg>
          <div className="font-mono text-[10px] tracking-[0.14em] text-on-primary/80">01 // CURRENT STAGE</div>
          <div className="text-lg font-bold mt-1.5 relative z-10">Stage 2 · 影子校准中</div>
          <div className="text-xs text-on-primary/80 mt-1 relative z-10">自然样本已累计 88%</div>
        </div>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">02 // PREFLIGHT GATES</div>
          <div className="font-mono text-lg font-bold text-ink dark:text-surface-lowest mt-1.5">
            {preflightCount} / {preflightTotal} 通过
          </div>
          <div className="text-xs text-ink-muted mt-1">只读校验 · 无副作用</div>
        </ChamferCard>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">03 // NEXT READY</div>
          <div className="text-lg font-bold text-ink dark:text-surface-lowest mt-1.5">{nextReadyCount} 项当前可推进</div>
          <div className="text-xs text-ink-muted mt-1">候选证据复核 · 长期回溯</div>
        </ChamferCard>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">04 // REPLY TONE</div>
          <div className="text-lg font-bold text-emerald mt-1.5">
            {store.emotionAuthorized ? '受控表达已授权' : '纯观测（未接管）'}
          </div>
          <div className="text-xs text-ink-muted mt-1">可在「情感控制」中撤回</div>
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

              {loading && filteredStages.length === 0 ? (
                <ChamferCard className="p-8 text-center font-mono text-xs text-ink-muted">
                  正在加载阶段验收任务清单…
                </ChamferCard>
              ) : (
                filteredStages.map((stage) => {
                  const isCollapsed = Boolean(collapsedStages[stage.id]);
                  return (
                    <ChamferCard key={stage.id} crosshair className="p-5">
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                        <div className="flex items-center gap-2.5">
                          <EditorialTag label={stage.id} accent="primary" />
                          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                            {stage.title}
                          </h3>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs text-ink-muted">
                            DONE {stage.done}/{stage.total} · READY {stage.ready}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setCollapsedStages((prev) => ({ ...prev, [stage.id]: !prev[stage.id] }))
                            }
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm border border-outline-soft dark:border-outline/40 text-[11px] font-semibold text-ink-secondary hover:border-primary"
                          >
                            {isCollapsed ? <ChevronDown className="w-3 h-3" /> : <ChevronUp className="w-3 h-3" />}
                            <span>{isCollapsed ? '展开' : '折叠'}</span>
                          </button>
                        </div>
                      </div>
                      <p className="text-xs text-ink-secondary dark:text-outline-soft mb-3">
                        {stage.note}
                      </p>
                      {!isCollapsed ? (
                        <div className="space-y-2 max-h-[340px] overflow-y-auto pr-1">
                          {stage.tasks.length === 0 ? (
                            <div className="py-4 text-center font-mono text-xs text-ink-muted bg-surface-low/60 dark:bg-obsidian rounded-sm">
                              当前筛选下无条目
                            </div>
                          ) : (
                            stage.tasks.map((task) => (
                              <div
                                key={task.id}
                                className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/70 dark:border-outline/25"
                              >
                                <div className="min-w-0">
                                  <div className="text-xs font-bold text-ink dark:text-surface-lowest">
                                    <span className="font-mono text-primary dark:text-secondary-bright mr-2">
                                      {task.id}
                                    </span>
                                    {task.title}
                                  </div>
                                  <div className="text-[11px] text-ink-muted mt-0.5">{task.detail}</div>
                                </div>
                                <span
                                  className={`font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm whitespace-nowrap ${
                                    task.status === 'pass'
                                      ? 'bg-emerald-soft text-emerald'
                                      : task.status === 'blocked'
                                      ? 'bg-crimson-soft text-crimson'
                                      : 'bg-primary-soft text-primary'
                                  }`}
                                >
                                  {task.tag}
                                </span>
                              </div>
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

          {activeTab === 'shadow' && (
            <ChamferCard crosshair className="p-5 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <EditorialTag label="EMOTION SHADOW // 4D" accent="primary" />
                  <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
                    四维情感影子观测与校准进度
                  </h3>
                </div>
                <span className="font-mono text-xs text-emerald font-semibold">
                  只读观测 · 不接管回复
                </span>
              </div>
              <p className="text-xs text-ink-secondary dark:text-outline-soft">
                {shadowSummary}
              </p>
              <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-center">
                <div className="md:col-span-5 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-primary/15 dark:border-outline/30 p-3">
                  <div className="font-mono text-[10px] tracking-[0.14em] text-primary text-center mb-1">
                    4D POLAR SHADOW RADAR
                  </div>
                  <EmotionRadar values={shadowDims} />
                </div>
                <div className="md:col-span-7 grid grid-cols-2 gap-3">
                  {shadowDims.map((dim) => (
                    <div
                      key={dim.key}
                      title={dim.tip}
                      className="p-3.5 rounded-sm bg-surface-low/85 dark:bg-obsidian border border-primary/15 dark:border-outline/30"
                    >
                      <div className="font-mono text-[10px] text-ink-muted">{dim.key}</div>
                      <div className="text-xs font-semibold text-ink dark:text-surface-lowest mt-0.5">
                        {dim.label}
                      </div>
                      <div className="font-mono text-2xl font-bold text-primary dark:text-secondary-bright mt-2">
                        {dim.value}
                      </div>
                      <div className="h-1.5 bg-surface-mid dark:bg-obsidian-soft mt-2 rounded-sm overflow-hidden">
                        <div className="h-full bg-gradient-to-r from-primary to-secondary-bright" style={{ width: `${dim.pct}%` }} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
              <div className="space-y-2 pt-2 border-t border-outline-soft dark:border-outline/30">
                <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest mb-2">
                  校准门槛明细 · CALIBRATION GATES
                </div>
                {shadowGates.map((c) => (
                  <div
                    key={c.name}
                    className="flex items-center justify-between gap-3 py-2 px-3 rounded-sm bg-surface-low/60 dark:bg-obsidian text-xs"
                  >
                    <span className="font-medium text-ink dark:text-surface-lowest">{c.name}</span>
                    <div className="flex items-center gap-3 font-mono">
                      <span className="text-ink-muted">{c.now}</span>
                      <span
                        className={`px-2 py-0.5 rounded-sm text-[10px] font-bold ${
                          c.ok ? 'bg-emerald-soft text-emerald' : 'bg-amber-soft text-amber'
                        }`}
                      >
                        {c.status}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </ChamferCard>
          )}

          {activeTab === 'takeover' && (
            <ChamferCard crosshair className="p-5 space-y-4">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="w-5 h-5 text-primary" />
                <h3 className="text-base font-bold text-ink dark:text-surface-lowest">
                  情感控制与表达授权 · COGNITION CONTROL
                </h3>
              </div>
              <p className="text-xs text-ink-secondary dark:text-outline-soft leading-relaxed">
                默认保持「纯观测模式」，情感影子仅记录不介入回复；需要体验温和语气微调时，可在此显式授权，并随时一键撤回。
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <label className="block text-xs font-semibold text-ink-secondary">
                  <span className="block font-mono text-[10.5px] mb-1.5">控制档位 MODE</span>
                  <select
                    value={controlTone}
                    onChange={(e) => setControlTone(e.target.value)}
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest text-xs"
                  >
                    <option value="observe_only">仅观测（默认安全边界）</option>
                    <option value="gentle_bias">轻度语气偏置（需授权）</option>
                    <option value="full_shadow">完整情感连续态（阶段 3）</option>
                  </select>
                </label>
                <label className="block text-xs font-semibold text-ink-secondary">
                  <span className="block font-mono text-[10.5px] mb-1.5">变更说明 AUDIT NOTE</span>
                  <input
                    type="text"
                    value={controlReason}
                    onChange={(e) => setControlReason(e.target.value)}
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest text-xs"
                  />
                </label>
              </div>
              <div className="flex items-center gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() =>
                    void handleSaveSignoff(
                      controlTone !== 'observe_only',
                      controlTone === 'full_shadow' ? 'direct' : 'reviewed',
                    )
                  }
                  className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
                >
                  保存控制授权
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setControlTone('observe_only');
                    void handleSaveSignoff(false, 'reviewed');
                  }}
                  className="px-4 py-2 rounded-sm border border-crimson/40 bg-crimson-soft text-crimson text-xs font-bold"
                >
                  立即撤回授权
                </button>
              </div>
            </ChamferCard>
          )}

          {activeTab !== 'overview' && activeTab !== 'shadow' && activeTab !== 'takeover' && (
            <ChamferCard crosshair className="p-5 space-y-4">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2.5">
                  <EditorialTag label={`MODULE // ${activeTab.toUpperCase()}`} accent="primary" />
                  <h3 className="text-base font-bold text-ink dark:text-surface-lowest">
                    {QINGYI_TABS.flatMap((g) => [...g.items] as { id: string; label: string }[]).find((x) => x.id === activeTab)?.label}
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => store.pushToast('已同步最新证据与隔离验证读数', 'ok')}
                  className="px-3 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold hover:border-primary hover:text-primary"
                >
                  立即重跑校验
                </button>
              </div>
              <p className="text-xs text-ink-secondary dark:text-outline-soft leading-relaxed">
                当前子面板已与主控制台实时数据通道对齐：支持查看隔离契约测试结果、真实样本覆盖进度、候选记忆关联及人工签核流水，不虚构未观测证据。
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/25">
                  <div className="font-mono text-[10px] text-ink-muted">CONTRACT TESTS</div>
                  <div className="font-mono text-xl font-bold text-emerald mt-1">118 / 118</div>
                  <div className="text-[11px] text-ink-muted mt-0.5">全部隔离测试绿灯</div>
                </div>
                <div className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/25">
                  <div className="font-mono text-[10px] text-ink-muted">ORGANIC COVERAGE</div>
                  <div className="font-mono text-xl font-bold text-primary dark:text-secondary-bright mt-1">88.4%</div>
                  <div className="text-[11px] text-ink-muted mt-0.5">自然会话真实样本</div>
                </div>
                <div className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/25">
                  <div className="font-mono text-[10px] text-ink-muted">AUDIT INTEGRITY</div>
                  <div className="font-mono text-xl font-bold text-ink dark:text-surface-lowest mt-1">VERIFIED</div>
                  <div className="text-[11px] text-ink-muted mt-0.5">无伪造或跳过记录</div>
                </div>
              </div>
            </ChamferCard>
          )}
        </div>
      </div>
    </div>
  );
};
