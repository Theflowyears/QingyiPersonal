import React, { useState } from 'react';
import { ChevronDown, ChevronUp, Play, RefreshCw, Search, ShieldCheck } from 'lucide-react';
import { ChamferCard, EditorialTag, EmotionRadar } from '../SanctumDecor';
import {
  ENG_GATES,
  RD_ENGINEERING,
  RD_KEYS,
  RD_ORGANIC,
  RD_STATUS,
  expressionStatus,
  formatObserved,
  formatStamp,
  qyIsDone,
  type AnnotateQueuePayload,
  type CapabilitiesPayload,
  type EvidenceIntervenePayload,
  type OrganicHistoryItem,
  type QingyiOverviewPayload,
  type RawPreflightCheck,
  type RawQingyiStage,
  type RawQingyiTask,
  type ReadinessCheckItem,
  type ReadinessPayload,
  type Stage3SignoffPayload,
} from './qingyiUtils';

export const TaskRowCard: React.FC<{
  readonly task: RawQingyiTask;
  readonly approval?: string;
  readonly canDecide?: boolean;
  readonly onDecide?: (taskId: string, decision: 'approve' | 'reject') => void;
}> = ({ task, approval, canDecide, onDecide }) => {
  const implOk = qyIsDone(task);
  const engOk = task.engineering === 'pass';
  const orgOk = task.organic === 'pass';
  return (
    <div className="p-3 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/70 dark:border-outline/25 space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs font-bold text-ink dark:text-surface-lowest min-w-0">
          <span className="font-mono text-primary dark:text-secondary-bright mr-2">{task.id}</span>
          <span>{task.title}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
          <span className={`px-1.5 py-0.5 rounded-sm font-bold ${implOk ? 'bg-emerald-soft text-emerald' : 'bg-surface-mid text-ink-muted'}`}>
            开发:{task.implementation || 'planned'}
          </span>
          <span className={`px-1.5 py-0.5 rounded-sm font-bold ${engOk ? 'bg-emerald-soft text-emerald' : task.engineering === 'blocked' ? 'bg-crimson-soft text-crimson' : 'bg-amber-soft text-amber'}`}>
            工程:{task.engineering || '-'}
          </span>
          <span className={`px-1.5 py-0.5 rounded-sm font-bold ${orgOk ? 'bg-emerald-soft text-emerald' : task.organic === 'blocked' ? 'bg-crimson-soft text-crimson' : 'bg-primary-soft text-primary'}`}>
            自然:{task.organic || '-'}
          </span>
          {approval ? (
            <span className={`px-1.5 py-0.5 rounded-sm font-bold ${approval === 'approve' ? 'bg-emerald-soft text-emerald' : 'bg-crimson-soft text-crimson'}`}>
              {approval === 'approve' ? '已批准' : '已否决'}
            </span>
          ) : null}
          {canDecide && onDecide ? (
            <>
              <button
                type="button"
                onClick={() => onDecide(task.id, 'approve')}
                className="px-2 py-0.5 rounded-sm bg-primary text-on-primary font-bold hover:bg-primary-bright"
              >
                同意
              </button>
              <button
                type="button"
                onClick={() => onDecide(task.id, 'reject')}
                className="px-2 py-0.5 rounded-sm border border-crimson/40 bg-crimson-soft text-crimson font-bold"
              >
                否决
              </button>
            </>
          ) : null}
        </div>
      </div>
      <div className="text-[11px] font-mono text-ink-muted">
        {task.release_ready ? '可发布 · ' : ''}
        {task.blocked_by && task.blocked_by.length ? `开发前置: ${task.blocked_by.join('、')}` : '无未完成开发前置'}
        {' · 验收前置: '}
        {task.acceptance_requires && task.acceptance_requires.length ? task.acceptance_requires.join('、') : '无'}
      </div>
    </div>
  );
};

/* ---------------- 02 // PREFLIGHT CHECKS ---------------- */
export const ChecksPane: React.FC<{
  readonly overview: QingyiOverviewPayload | null;
  readonly runningProfile: string | null;
  readonly onRunPreflight: (profile: 'evidence' | 'isolated') => void;
}> = ({ overview, runningProfile, onRunPreflight }) => {
  const report = overview?.report;
  const checks = report?.checks || [];
  const ident = overview?.identity;
  const bound =
    Boolean(report?.binding_digest) &&
    report?.binding_digest === ident?.binding_digest &&
    report?.data_identity_digest === ident?.data_identity_digest &&
    report?.catalog_version === ident?.catalog_version;
  const engChecks = checks.filter((c) => Boolean(ENG_GATES[c.id]));

  return (
    <div className="space-y-4">
      <ChamferCard crosshair className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <EditorialTag label="PREFLIGHT // READ-ONLY" accent="primary" />
            <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
              前置证据与隔离工程检测
            </h3>
            <p className="font-mono text-[11px] text-ink-muted mt-1">
              {report
                ? `catalog ${report.catalog_version || '-'} · ${overview?.report_source === 'round' ? '本轮巡检' : '上次作业'} ${formatStamp(report.checked_at)} · 状态 ${report.scope_status || '未知'} · ${bound ? '证据已绑定当前代码' : '报告已过期，进度以实时目录重算为准'}`
                : '尚无前置检测报告，点击右侧按钮只读扫描当前证据或运行隔离契约测试。'}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={Boolean(runningProfile)}
              onClick={() => onRunPreflight('evidence')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold disabled:opacity-60"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{runningProfile === 'evidence' ? '运行中…' : '运行前置检测'}</span>
            </button>
            <button
              type="button"
              disabled={Boolean(runningProfile)}
              onClick={() => onRunPreflight('isolated')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm border border-primary/40 bg-primary-soft/60 text-primary dark:text-secondary-bright text-xs font-bold disabled:opacity-60"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{runningProfile === 'isolated' ? '验证中…' : '运行 5 项隔离验证 (约30-60s)'}</span>
            </button>
          </div>
        </div>

        <div className="space-y-2 pt-2 border-t border-outline-soft/70">
          <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest">
            ① 五项隔离工程验证门 · ISOLATED CONTRACT GATES
          </div>
          {engChecks.length === 0 ? (
            <div className="py-5 text-center font-mono text-xs text-ink-muted bg-surface-low/60 dark:bg-obsidian rounded-sm">
              尚无工程验证读数（点击上方「运行 5 项隔离验证」生成最新绑定结果）
            </div>
          ) : (
            <div className="space-y-2">
              {engChecks.map((c: RawPreflightCheck) => {
                const ex = (c.observed?.execution || c.counts?.execution) as
                  | { run?: number; failures?: number; errors?: number }
                  | undefined;
                return (
                  <div key={c.id} className="p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/70 text-xs space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-mono font-bold text-ink dark:text-surface-lowest mr-2">{c.id}</span>
                        <span className="text-ink-muted">{ENG_GATES[c.id]}</span>
                      </div>
                      <span className={`font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm ${c.status === 'pass' ? 'bg-emerald-soft text-emerald' : 'bg-amber-soft text-amber'}`}>
                        {c.status || 'unknown'}
                      </span>
                    </div>
                    <div className="font-mono text-[10.5px] text-ink-muted">
                      {ex ? `运行 ${ex.run ?? 0} 例 · 失败 ${ex.failures ?? 0} · 错误 ${ex.errors ?? 0}` : '无执行读数（未绑定当前代码）'}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="space-y-2 pt-2 border-t border-outline-soft/70">
          <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest">
            ② 全量前置检查明细 ({checks.length})
          </div>
          <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
            {checks.length === 0 ? (
              <div className="py-6 text-center font-mono text-xs text-ink-muted">尚无检测明细</div>
            ) : (
              checks.map((c) => (
                <div key={c.id} className="p-3 rounded-sm bg-surface-low/75 dark:bg-obsidian border border-outline-soft/60 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="font-mono text-ink dark:text-surface-lowest">
                      {c.id} {c.message ? `· ${c.message}` : ''}
                    </strong>
                    <span className={`font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm ${c.status === 'pass' ? 'bg-emerald-soft text-emerald' : c.status === 'blocked' ? 'bg-crimson-soft text-crimson' : 'bg-amber-soft text-amber'}`}>
                      {c.status || 'unknown'}
                    </span>
                  </div>
                  {c.counts ? (
                    <div className="font-mono text-[10.5px] text-ink-muted break-all">{formatObserved(c.counts)}</div>
                  ) : null}
                  {c.limitations?.map((lim, i) => (
                    <div key={i} className="text-[11px] text-ink-secondary dark:text-outline-soft">
                      · {lim}
                    </div>
                  ))}
                </div>
              ))
            )}
          </div>
        </div>
      </ChamferCard>
    </div>
  );
};

/* ---------------- 03 // FULL ROADMAP ---------------- */
export const RoadmapPane: React.FC<{
  readonly stages: RawQingyiStage[];
  readonly tasks: RawQingyiTask[];
  readonly approvals: Record<string, string>;
}> = ({ stages, tasks, approvals }) => {
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();

  return (
    <div className="space-y-4">
      <ChamferCard className="p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <EditorialTag label="CATALOG // FULL ROADMAP" accent="primary" />
          <div className="text-xs text-ink-muted mt-1">完整阶段目录与全部 {tasks.length} 项任务算法依赖关系</div>
        </div>
        <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian min-w-[220px]">
          <Search className="w-3.5 h-3.5 text-ink-muted shrink-0" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索任务编号或标题…"
            className="flex-1 bg-transparent text-xs text-ink dark:text-surface-lowest focus:outline-none"
          />
        </div>
      </ChamferCard>
      {stages.map((st) => {
        const list = tasks.filter(
          (t) => t.stage === st.id && (!q || t.id.toLowerCase().includes(q) || t.title.toLowerCase().includes(q)),
        );
        if (q && list.length === 0) return null;
        return (
          <ChamferCard key={st.id} crosshair className="p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <strong className="text-sm text-ink dark:text-surface-lowest">{st.name || st.id}</strong>
              <span className="font-mono text-[10.5px] text-ink-muted">{list.length} TASKS</span>
            </div>
            {st.purpose ? <p className="text-xs text-ink-muted">{st.purpose}</p> : null}
            <div className="space-y-2 max-h-[320px] overflow-y-auto pr-1">
              {list.length === 0 ? (
                <div className="py-4 text-center font-mono text-xs text-ink-muted">本阶段暂无任务条目</div>
              ) : (
                list.map((t) => <TaskRowCard key={t.id} task={t} approval={approvals[t.id]} />)
              )}
            </div>
          </ChamferCard>
        );
      })}
    </div>
  );
};

/* ---------------- 04 // CAPABILITIES LEDGER ---------------- */
export const CapabilitiesPane: React.FC<{
  readonly data: CapabilitiesPayload | null;
  readonly loading: boolean;
  readonly evalBusy: boolean;
  readonly onRefresh: () => void;
  readonly onEvaluate: () => void;
}> = ({ data, loading, evalBusy, onRefresh, onEvaluate }) => {
  const [showCases, setShowCases] = useState(true);
  const labels: Array<readonly [string, string]> = [
    ['implemented', '代码存在'],
    ['wired', '真实接线'],
    ['exercised', '请求使用'],
    ['evaluated', '独立评测'],
    ['released', '发布绑定'],
  ];
  const caps = data?.capabilities || {};
  const ev = data?.evaluation;
  const wb = data?.worldbook;
  const reqs = data?.requests || [];

  return (
    <ChamferCard crosshair className="p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <EditorialTag label="CAPABILITIES // LEDGER" accent="primary" />
          <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
            真实能力账本与确定性结构回放
          </h3>
          <p className="font-mono text-[11px] text-ink-muted mt-1">
            累计活跃记忆请求 {data?.active_memory_requests ?? 0} 次 · 世界书 {wb?.entries ?? 0} 条 ({wb?.trust_level || '未导入'} · 许可 {wb?.license_status || 'unknown'})
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-soft text-xs font-semibold hover:border-primary"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>刷新</span>
          </button>
          <button
            type="button"
            disabled={evalBusy}
            onClick={onEvaluate}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold disabled:opacity-60"
          >
            <Play className="w-3.5 h-3.5" />
            <span>{evalBusy ? '回放评测中…' : '运行隔离回放'}</span>
          </button>
        </div>
      </div>

      {loading && !data ? (
        <div className="py-10 text-center font-mono text-xs text-ink-muted">正在加载能力账本…</div>
      ) : (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {Object.entries(caps).map(([name, flags]) => (
              <div key={name} className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 space-y-2">
                <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest">{name}</div>
                <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
                  {labels.map(([k, lab]) => {
                    const ok = Boolean(flags?.[k]);
                    return (
                      <span key={k} className={`px-2 py-0.5 rounded-sm font-bold ${ok ? 'bg-emerald-soft text-emerald' : 'bg-crimson-soft text-crimson'}`}>
                        {lab}:{ok ? '是' : '否'}
                      </span>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>

          <div className="pt-2 border-t border-outline-soft/70 space-y-2">
            <div className="flex items-center justify-between">
              <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest">
                确定性回放结果：{ev?.passed ?? 0} / {ev?.total ?? 0}（失败 {ev?.failed ?? 0}）
              </div>
              <button
                type="button"
                onClick={() => setShowCases((s) => !s)}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-primary"
              >
                {showCases ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                <span>{showCases ? '收起用例' : '展开用例'}</span>
              </button>
            </div>
            {showCases ? (
              <div className="space-y-1.5 max-h-[240px] overflow-y-auto pr-1 text-xs">
                {(ev?.cases || []).length === 0 ? (
                  <div className="py-4 text-center font-mono text-ink-muted">暂无回放用例</div>
                ) : (
                  (ev?.cases || []).map((c, idx) => (
                    <div key={idx} className="p-2.5 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/60">
                      <div className="flex items-center justify-between font-mono text-[11px]">
                        <strong className="text-ink dark:text-surface-lowest">{c.name}</strong>
                        <span className={c.passed ? 'text-emerald font-bold' : 'text-crimson font-bold'}>
                          {c.passed ? 'PASS' : 'FAIL'}
                        </span>
                      </div>
                      <div className="font-mono text-[10px] text-ink-muted mt-0.5 truncate">
                        期望 {JSON.stringify(c.expected)} · 实际 {JSON.stringify(c.actual)}
                      </div>
                    </div>
                  ))
                )}
              </div>
            ) : null}
          </div>

          <div className="pt-2 border-t border-outline-soft/70 space-y-2">
            <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest">
              近期真实请求关联轨迹 ({reqs.length})
            </div>
            <div className="space-y-2 max-h-[260px] overflow-y-auto pr-1 text-xs">
              {reqs.length === 0 ? (
                <div className="py-4 text-center font-mono text-ink-muted">暂无真实请求轨迹记录</div>
              ) : (
                reqs
                  .slice()
                  .reverse()
                  .map((r, idx) => (
                    <div key={idx} className="p-2.5 rounded-sm bg-surface-low/70 dark:bg-obsidian border border-outline-soft/60 space-y-1">
                      <div className="font-mono text-[11px] font-bold text-primary">
                        请求 {String(r.request_sha256 || '').slice(0, 12)} · {r.scene || '-'}
                      </div>
                      <div className="font-mono text-[10px] text-ink-muted">
                        召回:{r.runtime?.status || '旧请求'} · 纠错:{r.runtime?.correction || 'normal'} · 查询:{(r.runtime?.queries || []).length} · 路径:{(r.runtime?.paths || []).length}
                      </div>
                    </div>
                  ))
              )}
            </div>
          </div>
        </>
      )}
    </ChamferCard>
  );
};

/* ---------------- 05 // MEMORY & RIPPLE TASKS ---------------- */
export const MemoryGraphPane: React.FC<{
  readonly tasks: RawQingyiTask[];
  readonly approvals: Record<string, string>;
}> = ({ tasks, approvals }) => {
  const groups: Array<{ title: string; list: RawQingyiTask[] }> = [
    { title: '01 // 当前记忆切片 (A02 / A03 / A04)', list: tasks.filter((t) => ['A02', 'A03', 'A04'].includes(t.id)) },
    { title: '02 // 逐命题来源与撤回 (M 阶段)', list: tasks.filter((t) => t.id.startsWith('M')) },
    { title: '03 // Ripple 受限联想扩散 (R 阶段)', list: tasks.filter((t) => t.id.startsWith('R')) },
  ];
  return (
    <div className="space-y-4">
      <ChamferCard className="p-4">
        <EditorialTag label="MEMORY & RIPPLE" accent="primary" />
        <p className="text-xs text-ink-secondary dark:text-outline-soft mt-2">
          开发前置与发布验收分开：Ripple 未完成不会阻塞阶段 1（N1/N2/N3）日常记忆闭环。
        </p>
      </ChamferCard>
      {groups.map((g) => (
        <ChamferCard key={g.title} crosshair className="p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-mono font-bold text-ink dark:text-surface-lowest">{g.title}</h3>
            <span className="font-mono text-[10px] text-ink-muted">{g.list.length} TASKS</span>
          </div>
          <div className="space-y-2 max-h-[280px] overflow-y-auto pr-1">
            {g.list.length === 0 ? (
              <div className="py-4 text-center font-mono text-xs text-ink-muted">暂无对应任务</div>
            ) : (
              g.list.map((t) => <TaskRowCard key={t.id} task={t} approval={approvals[t.id]} />)
            )}
          </div>
        </ChamferCard>
      ))}
    </div>
  );
};

/* ---------------- 06 // SHADOW ---------------- */
export const ShadowPane: React.FC<{
  readonly dims: Array<{ key: string; label: string; value: string; pct: number; tip: string }>;
  readonly gates: Array<{ name: string; now: string; status: string; ok: boolean }>;
  readonly summary: string;
}> = ({ dims, gates, summary }) => (
  <ChamferCard crosshair className="p-5 space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <EditorialTag label="EMOTION SHADOW // 4D" accent="primary" />
        <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
          四维情感影子观测与校准进度
        </h3>
      </div>
      <span className="font-mono text-xs text-emerald font-semibold">只读观测 · 不接管回复</span>
    </div>
    <p className="text-xs text-ink-secondary dark:text-outline-soft">{summary}</p>
    <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-center">
      <div className="md:col-span-5 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-primary/15 dark:border-outline/30 p-3">
        <div className="font-mono text-[10px] tracking-[0.14em] text-primary text-center mb-1">4D POLAR SHADOW RADAR</div>
        <EmotionRadar values={dims} />
      </div>
      <div className="md:col-span-7 grid grid-cols-2 gap-3">
        {dims.map((dim) => (
          <div key={dim.key} title={dim.tip} className="p-3.5 rounded-sm bg-surface-low/85 dark:bg-obsidian border border-primary/15 dark:border-outline/30">
            <div className="font-mono text-[10px] text-ink-muted">{dim.key}</div>
            <div className="text-xs font-semibold text-ink dark:text-surface-lowest mt-0.5">{dim.label}</div>
            <div className="font-mono text-2xl font-bold text-primary dark:text-secondary-bright mt-2">{dim.value}</div>
            <div className="h-1.5 bg-surface-mid dark:bg-obsidian-soft mt-2 rounded-sm overflow-hidden">
              <div className="h-full bg-gradient-to-r from-primary to-secondary-bright" style={{ width: `${dim.pct}%` }} />
            </div>
          </div>
        ))}
      </div>
    </div>
    <div className="space-y-2 pt-2 border-t border-outline-soft dark:border-outline/30">
      <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest mb-2">校准门槛明细 · CALIBRATION GATES</div>
      {gates.length === 0 ? (
        <div className="py-5 text-center font-mono text-xs text-ink-muted">正在读取影子校准门槛…</div>
      ) : (
        gates.map((c) => (
          <div key={c.name} className="flex items-center justify-between gap-3 py-2 px-3 rounded-sm bg-surface-low/60 dark:bg-obsidian text-xs">
            <span className="font-medium text-ink dark:text-surface-lowest">{c.name}</span>
            <div className="flex items-center gap-3 font-mono">
              <span className="text-ink-muted">{c.now}</span>
              <span className={`px-2 py-0.5 rounded-sm text-[10px] font-bold ${c.ok ? 'bg-emerald-soft text-emerald' : 'bg-amber-soft text-amber'}`}>{c.status}</span>
            </div>
          </div>
        ))
      )}
    </div>
  </ChamferCard>
);

/* ---------------- 07 // EVIDENCE READINESS ---------------- */
export const EvidencePane: React.FC<{
  readonly readiness: ReadinessPayload | null;
  readonly loading: boolean;
  readonly onRefresh: () => void;
}> = ({ readiness, loading, onRefresh }) => {
  const p = readiness?.phase25;
  const checks = p?.checks || [];
  const engPass = RD_ENGINEERING.filter((k) => checks.find((c) => c.key === k)?.status === 'pass').length;
  const orgPass = RD_ORGANIC.filter((k) => checks.find((c) => c.key === k)?.status === 'pass').length;
  const obs = p?.observation;
  const rel = p?.observation_release;

  return (
    <ChamferCard crosshair className="p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <EditorialTag label="PHASE 2.5 // READINESS" accent="primary" />
          <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
            阶段 2.5 准入证据与观测边界管理
          </h3>
          <p className="font-mono text-[11px] text-ink-muted mt-1">
            审计时间 {formatStamp(readiness?.checked_at)} · 统计窗口 {p?.window_seconds ? `${Math.round(p.window_seconds / 3600)} 小时` : '-'} · 工程门槛 {engPass}/{RD_ENGINEERING.length} · 自然覆盖 {orgPass}/{RD_ORGANIC.length}
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-soft text-xs font-semibold hover:border-primary"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>重跑只读核查</span>
        </button>
      </div>

      {loading && !readiness ? (
        <div className="py-10 text-center font-mono text-xs text-ink-muted">正在读取阶段 2.5 准入账本…</div>
      ) : !p ? (
        <div className="py-8 text-center font-mono text-xs text-crimson">
          准入判定暂不可读（{readiness?.error || '接口未返回'}）— 读不到绝不默认给绿灯
        </div>
      ) : (
        <>
          <div className="p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-primary/20 text-xs space-y-1">
            <div className="font-mono text-[11px] font-bold text-primary">
              观测状态：{obs?.status || '-'} · {obs?.label || ''} · 发布校验：{rel?.valid ? '有效' : rel?.reason || '未配置'}
            </div>
            <div className="text-ink-secondary dark:text-outline-soft">
              {obs?.reason || (p.blockers?.length ? `待通过 ${p.blockers.length} 项：${p.blockers.map((k) => RD_KEYS[k] || k).join('、')}` : '当前窗口各项准入检查通过')}
            </div>
          </div>

          <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
            {checks.map((c: ReadinessCheckItem) => {
              const st = RD_STATUS[c.status] || [c.status || '未知', 'amber' as const];
              const badgeCls =
                st[1] === 'emerald'
                  ? 'bg-emerald-soft text-emerald'
                  : st[1] === 'crimson'
                  ? 'bg-crimson-soft text-crimson'
                  : 'bg-amber-soft text-amber';
              return (
                <div key={c.key} className="p-3 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/70 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="text-ink dark:text-surface-lowest">
                      {RD_KEYS[c.key] || c.key} <span className="font-mono text-ink-muted font-normal">({c.key})</span>
                    </strong>
                    <span className={`font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm ${badgeCls}`}>{st[0]}</span>
                  </div>
                  <div className="font-mono text-[10.5px] text-ink-muted break-all">{formatObserved(c.observed)}</div>
                  {c.reason ? <div className="text-[11px] text-ink-secondary dark:text-outline-soft">{c.reason}</div> : null}
                </div>
              );
            })}
          </div>
        </>
      )}
    </ChamferCard>
  );
};

/* ---------------- 08 // EVIDENCE INTERVENE ---------------- */
export const IntervenePane: React.FC<{
  readonly data: EvidenceIntervenePayload | null;
  readonly loading: boolean;
  readonly busy: boolean;
  readonly onRefresh: () => void;
  readonly onRunConsolidation: (mode: 'history' | 'new') => void;
  readonly onRepairAction: (actionId: string) => void;
}> = ({ data, loading, busy, onRefresh, onRunConsolidation, onRepairAction }) => {
  const sv = data?.self_view;
  const cs = data?.consolidation;
  const unlinked = data?.unlinked || [];

  return (
    <div className="space-y-4">
      <ChamferCard crosshair className="p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <EditorialTag label="SELF-VIEW GROUNDING" accent="primary" />
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mt-2">
              自我修订（self_view_grounding）
            </h3>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-soft text-xs font-semibold hover:border-primary"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>刷新</span>
          </button>
        </div>
        <div className="font-mono text-xs text-ink dark:text-surface-lowest">
          累计 {sv?.total ?? 0} 条 · 近24h {sv?.in_window ?? 0} 条 · 上次修订 {sv?.last_age_hours != null ? `${sv.last_age_hours} 小时前` : '从未'}
        </div>
        {cs?.result ? (
          <div className="text-xs text-ink-muted font-mono">
            上次{cs.mode === 'new' ? '整理新对话' : '历史回顾'}：
            {cs.result.ok ? `变化=${cs.result.changed ? '有' : '无'} 读${cs.result.count ?? 0}条` : cs.result.reason || '未完成'}
          </div>
        ) : null}
        <div className="flex flex-wrap gap-2 pt-1">
          <button
            type="button"
            disabled={busy}
            onClick={() => onRunConsolidation('history')}
            className="px-3.5 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold disabled:opacity-60"
          >
            从历史修订（近14天对话）
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onRunConsolidation('new')}
            className="px-3.5 py-1.5 rounded-sm border border-primary/40 bg-primary-soft/60 text-primary dark:text-secondary-bright text-xs font-bold disabled:opacity-60"
          >
            整理新对话
          </button>
        </div>
      </ChamferCard>

      <ChamferCard crosshair className="p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
            缺证据的动作（action_evidence）· {unlinked.length} 条
          </h3>
        </div>
        <div className="space-y-2 max-h-[340px] overflow-y-auto pr-1">
          {loading && !data ? (
            <div className="py-8 text-center font-mono text-xs text-ink-muted">正在加载介入清单…</div>
          ) : unlinked.length === 0 ? (
            <div className="py-8 text-center font-mono text-xs text-emerald">没有缺证据的动作</div>
          ) : (
            unlinked.map((a) => (
              <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/70 text-xs">
                <div className="min-w-0">
                  <div className="font-mono font-bold text-ink dark:text-surface-lowest">
                    {a.id} · {a.kind} · {a.state}
                  </div>
                  <div className="font-mono text-[10.5px] text-ink-muted">
                    {a.scope || a.session || '-'} · refs={JSON.stringify(a.refs || [])}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onRepairAction(a.id)}
                  className="px-3 py-1 rounded-sm bg-primary text-on-primary text-xs font-bold disabled:opacity-60"
                >
                  补挂真实来源
                </button>
              </div>
            ))
          )}
        </div>
      </ChamferCard>
    </div>
  );
};

/* ---------------- 09 // TAKEOVER CONTROL ---------------- */
export const TakeoverPane: React.FC<{
  readonly signoff: Stage3SignoffPayload | null;
  readonly readiness: ReadinessPayload | null;
  readonly controlTone: string;
  readonly controlReason: string;
  readonly onChangeTone: (v: string) => void;
  readonly onChangeReason: (v: string) => void;
  readonly onSave: (granted: boolean, mode: 'reviewed' | 'direct') => void;
}> = ({ signoff, readiness, controlTone, controlReason, onChangeTone, onChangeReason, onSave }) => {
  const checks = readiness?.phase25?.checks || [];
  const checkMap = Object.fromEntries(checks.map((c) => [c.key, c]));
  const engPass = RD_ENGINEERING.filter((k) => checkMap[k]?.status === 'pass').length;
  const orgKeys = [...RD_ORGANIC, 'ledger_integrity', 'shadow_review'];
  const orgPass = orgKeys.filter((k) => checkMap[k]?.status === 'pass').length;

  return (
    <div className="space-y-4">
      <ChamferCard crosshair className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="w-5 h-5 text-primary" />
            <h3 className="text-base font-bold text-ink dark:text-surface-lowest">
              情感控制与表达授权 · {expressionStatus(signoff)}
            </h3>
          </div>
          {signoff?.signoff?.at ? (
            <span className="font-mono text-[10.5px] text-ink-muted">
              授权记录：{formatStamp(signoff.signoff.at)}
            </span>
          ) : null}
        </div>
        <p className="text-xs text-ink-secondary dark:text-outline-soft leading-relaxed">
          {signoff?.source === 'neutral'
            ? '当前实时情感状态暂不可用，回复采用平稳语气。恢复后自动接入实时情感内核。'
            : signoff?.active
            ? '实时情感内核正在为聊天回复提供语气和节奏投影，可随时一键撤回。'
            : '默认保持「纯观测模式」，情感影子仅记录不介入回复；需要时可在此显式授权。'}
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <label className="block text-xs font-semibold text-ink-secondary">
            <span className="block font-mono text-[10.5px] mb-1.5">控制档位 MODE</span>
            <select
              value={controlTone}
              onChange={(e) => onChangeTone(e.target.value)}
              className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest text-xs"
            >
              <option value="observe_only">仅观测（默认安全边界）</option>
              <option value="gentle_bias">轻度语气偏置（需阶段验收）</option>
              <option value="full_shadow">直接接管实时情感内核（阶段 3）</option>
            </select>
          </label>
          <label className="block text-xs font-semibold text-ink-secondary">
            <span className="block font-mono text-[10.5px] mb-1.5">变更说明 AUDIT NOTE</span>
            <input
              type="text"
              value={controlReason}
              onChange={(e) => onChangeReason(e.target.value)}
              placeholder="可选：说明本次授权或撤回原因…"
              className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest text-xs"
            />
          </label>
        </div>
        <div className="flex items-center gap-2.5 pt-2">
          <button
            type="button"
            onClick={() => onSave(controlTone !== 'observe_only', controlTone === 'full_shadow' ? 'direct' : 'reviewed')}
            className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
          >
            保存控制授权
          </button>
          <button
            type="button"
            onClick={() => {
              onChangeTone('observe_only');
              onSave(false, 'reviewed');
            }}
            className="px-4 py-2 rounded-sm border border-crimson/40 bg-crimson-soft text-crimson text-xs font-bold"
          >
            立即撤回授权
          </button>
        </div>
      </ChamferCard>

      <ChamferCard className="p-5 space-y-3">
        <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest">
          阶段接管门前进度 · 工程 {engPass}/{RD_ENGINEERING.length} · 自然 {orgPass}/{orgKeys.length}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 max-h-[300px] overflow-y-auto pr-1">
          {[
            { title: '① 工程验证（隔离契约）', keys: RD_ENGINEERING },
            { title: '② 自然样本（真实累积）', keys: orgKeys },
          ].map((grp) => (
            <div key={grp.title} className="space-y-1.5">
              <div className="font-mono text-[11px] font-bold text-primary">{grp.title}</div>
              {grp.keys.map((k) => {
                const c = checkMap[k];
                const ok = c?.status === 'pass';
                return (
                  <div key={k} className="flex items-center justify-between p-2 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/60 text-xs">
                    <span>{RD_KEYS[k] || k}</span>
                    <span className={`font-mono text-[10px] font-bold px-1.5 py-0.5 rounded-sm ${ok ? 'bg-emerald-soft text-emerald' : 'bg-amber-soft text-amber'}`}>
                      {c?.status || 'unknown'}
                    </span>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </ChamferCard>
    </div>
  );
};

/* ---------------- 10 // MANUAL REVIEW ---------------- */
export const ReviewPane: React.FC<{
  readonly tasks: RawQingyiTask[];
  readonly approvals: Record<string, string>;
  readonly onDecide: (taskId: string, decision: 'approve' | 'reject') => void;
}> = ({ tasks, approvals, onDecide }) => {
  const need = tasks.filter((t) => t.authorization === 'manual_review' || t.manual_review);
  return (
    <ChamferCard crosshair className="p-5 space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <EditorialTag label="REVIEW // LEDGER" accent="primary" />
          <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
            待人工评审签核任务 ({need.length})
          </h3>
        </div>
        <span className="font-mono text-xs text-ink-muted">
          已签核 {need.filter((t) => Boolean(approvals[t.id])).length} / {need.length}
        </span>
      </div>
      <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
        {need.length === 0 ? (
          <div className="py-10 text-center font-mono text-xs text-ink-muted">当前没有待人工评审的任务</div>
        ) : (
          need.map((t) => (
            <TaskRowCard key={t.id} task={t} approval={approvals[t.id]} canDecide onDecide={onDecide} />
          ))
        )}
      </div>
    </ChamferCard>
  );
};

/* ---------------- 11 // ANNOTATE PROVENANCE ---------------- */
export const AnnotatePane: React.FC<{
  readonly data: AnnotateQueuePayload | null;
  readonly loading: boolean;
  readonly busy: boolean;
  readonly onRefresh: () => void;
  readonly onAutolink: () => void;
  readonly onSubmit: (sample: NonNullable<AnnotateQueuePayload['samples']>[number], eventIds: string[], note: string) => void;
  readonly onConfirm: (sample: NonNullable<AnnotateQueuePayload['samples']>[number], note: string) => void;
  readonly onDelete: (sample: NonNullable<AnnotateQueuePayload['samples']>[number]) => void;
}> = ({ data, loading, busy, onRefresh, onAutolink, onSubmit, onConfirm, onDelete }) => {
  const [selectedCands, setSelectedCands] = useState<Record<string, string[]>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});

  const mp = data?.status?.memory_provenance;
  const total = mp?.total ?? 0;
  const sourced = mp?.sourced ?? 0;
  const pct = total > 0 ? Math.round((sourced * 100) / total) : 0;
  const samples = data?.samples || [];

  const toggleCand = (sampleId: string, candId: string) => {
    setSelectedCands((prev) => {
      const cur = prev[sampleId] || [];
      return {
        ...prev,
        [sampleId]: cur.includes(candId) ? cur.filter((x) => x !== candId) : [...cur, candId],
      };
    });
  };

  return (
    <ChamferCard crosshair className="p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <EditorialTag label="ANNOTATE // PROVENANCE" accent="primary" />
          <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
            记忆逐命题人工来源标注
          </h3>
          <div className="font-mono text-[11px] text-ink-muted mt-1">
            来源覆蓋 {sourced} / {total}（{pct}%） · 门槛 {mp?.status || '-'} · 已绑定 {data?.status?.annotated ?? 0} · 已确认保留 {data?.status?.reviewed ?? 0}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-soft text-xs font-semibold hover:border-primary"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>刷新队列</span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onAutolink}
            className="px-3 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold disabled:opacity-60"
          >
            自动绑定（逐字可定位）
          </button>
        </div>
      </div>

      <div className="h-2 rounded-sm bg-surface-mid dark:bg-obsidian overflow-hidden">
        <div className="h-full bg-gradient-to-r from-primary to-secondary-bright transition-all" style={{ width: `${pct}%` }} />
      </div>

      <div className="space-y-3 max-h-[460px] overflow-y-auto pr-1">
        {loading && !data ? (
          <div className="py-10 text-center font-mono text-xs text-ink-muted">正在加载待标注样本队列…</div>
        ) : samples.length === 0 ? (
          <div className="py-10 text-center font-mono text-xs text-emerald">没有待标注的样本（可能均已绑定来源）</div>
        ) : (
          samples.map((s) => {
            const key = `${s.store}:${s.id}`;
            const picked = selectedCands[key] || [];
            const note = notes[key] || '';
            return (
              <div key={key} className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 space-y-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-ink dark:text-surface-lowest">
                    {s.store === 'persona' ? '个人记忆' : '群事实'} · {s.kind || '-'}
                  </strong>
                  <span className="font-mono text-[10px] text-ink-muted">{s.id}</span>
                </div>
                <p className="text-ink dark:text-surface-lowest font-medium leading-relaxed">{s.text}</p>
                <div className="space-y-1.5">
                  {!(s.candidates && s.candidates.length) ? (
                    <div className="font-mono text-[11px] text-ink-muted">未匹配到候选真实事件（可能为历史 legacy 记忆，不能补造来源）</div>
                  ) : (
                    s.candidates.map((c) => (
                      <label key={c.id} className="flex items-start gap-2 p-2 rounded-sm bg-surface-lowest/85 dark:bg-obsidian-soft border border-outline-soft/60 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={picked.includes(c.id)}
                          onChange={() => toggleCand(key, c.id)}
                          className="mt-0.5 accent-primary"
                        />
                        <div className="flex-1 min-w-0 space-y-1">
                          <div className="text-[11.5px]">
                            {c.actor ? <strong className="mr-1">{c.actor}:</strong> : null}
                            {c.ts ? <span className="font-mono text-[10px] text-ink-muted mr-1.5">{formatStamp(c.ts)}</span> : null}
                            <span>{c.text || (c.image_only ? '仅图片，请确认是否相关' : '')}</span>
                          </div>
                          {c.images?.length ? (
                            <div className="flex flex-wrap gap-1.5">
                              {c.images.map((u, idx) => (
                                <img key={idx} src={u} alt="候选图片" loading="lazy" className="w-16 h-16 object-cover rounded-sm border border-outline-soft" />
                              ))}
                            </div>
                          ) : null}
                        </div>
                        <span className="font-mono text-[10px] text-ink-muted shrink-0">
                          {c.image_only ? '图片' : `重合 ${c.score ?? 0}`}
                        </span>
                      </label>
                    ))
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <input
                    type="text"
                    value={note}
                    onChange={(e) => setNotes((prev) => ({ ...prev, [key]: e.target.value }))}
                    placeholder="备注（可选）…"
                    className="flex-1 min-w-[160px] px-2.5 py-1.5 rounded-sm border border-outline-soft bg-surface-lowest dark:bg-obsidian-soft text-xs"
                  />
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onSubmit(s, picked, note)}
                    className="px-3 py-1.5 rounded-sm bg-primary text-on-primary font-bold disabled:opacity-60"
                  >
                    绑定所选来源
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onConfirm(s, note)}
                    className="px-3 py-1.5 rounded-sm border border-primary/40 text-primary font-bold disabled:opacity-60"
                  >
                    确认无误，保留
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onDelete(s)}
                    className="px-3 py-1.5 rounded-sm border border-crimson/40 bg-crimson-soft text-crimson font-bold disabled:opacity-60"
                  >
                    删除
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </ChamferCard>
  );
};

/* ---------------- 12 // ORGANIC HISTORY ---------------- */
export const OrganicPane: React.FC<{
  readonly history: OrganicHistoryItem[];
  readonly loading: boolean;
  readonly onRefresh: () => void;
}> = ({ history, loading, onRefresh }) => {
  const last = history.length > 0 ? history[history.length - 1] : null;
  const prev = history.length > 1 ? history[history.length - 2] : null;
  const gates = last?.gates || {};

  return (
    <ChamferCard crosshair className="p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <EditorialTag label="ORGANIC // SNAPSHOTS" accent="primary" />
          <h3 className="text-base font-bold text-ink dark:text-surface-lowest mt-2">
            自然样本真实累积流水
          </h3>
          <div className="font-mono text-[11px] text-ink-muted mt-1">
            {last ? `共 ${history.length} 个快照 · 最近写入 ${formatStamp(last.at)}` : '尚未累积自然样本快照，随日常对话与巡检从零增长'}
          </div>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-soft text-xs font-semibold hover:border-primary"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>刷新</span>
        </button>
      </div>
      <div className="space-y-2 max-h-[420px] overflow-y-auto pr-1">
        {loading && history.length === 0 ? (
          <div className="py-10 text-center font-mono text-xs text-ink-muted">正在加载自然样本历史快照…</div>
        ) : !last ? (
          <div className="py-10 text-center font-mono text-xs text-ink-muted">还没有累积快照，等待下一轮巡检写入</div>
        ) : (
          Object.entries(gates).map(([k, g]) => {
            const obs = g.observed || {};
            const po = prev?.gates?.[k]?.observed || {};
            const deltas = prev
              ? Object.entries(obs)
                  .filter(([f, v]) => typeof v === 'number' && typeof po[f] === 'number' && v !== po[f])
                  .map(([f, v]) => `${f}: ${String(po[f])}→${String(v)}`)
              : [];
            return (
              <div key={k} className="p-3 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/70 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <strong className="font-mono text-ink dark:text-surface-lowest">{RD_KEYS[k] || k} ({k})</strong>
                  <span className={`font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm ${g.status === 'pass' ? 'bg-emerald-soft text-emerald' : 'bg-amber-soft text-amber'}`}>
                    {g.status || '-'}
                  </span>
                </div>
                <div className="font-mono text-[10.5px] text-ink-muted break-all">{formatObserved(obs)}</div>
                {prev ? (
                  <div className="font-mono text-[10px] text-primary">
                    {deltas.length ? `较上次变化：${deltas.join(', ')}` : '较上次：无变化'}
                  </div>
                ) : null}
              </div>
            );
          })
        )}
      </div>
    </ChamferCard>
  );
};
