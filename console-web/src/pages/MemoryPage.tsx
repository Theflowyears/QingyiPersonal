import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, RefreshCw, Search, Trash2 } from 'lucide-react';
import { apiFetch, formatRelativeTime, getBootConfig } from '../api/client';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, PageBanner } from '../components/SanctumDecor';

export interface MemoryPageProps {
  readonly store: ConsoleStore;
}

interface GroupFactRow {
  readonly tag: string;
  readonly body: string;
  readonly time: string;
  readonly status?: string;
  readonly sources?: number;
}

interface GroupMemoryTotals {
  readonly facts: number;
  readonly source_linked: number;
  readonly archived: number;
  readonly pending_review: number;
  readonly historical_summaries: number;
}

export const MemoryPage: React.FC<MemoryPageProps> = ({ store }) => {
  const isProd = getBootConfig().production;
  const [selectedKey, setSelectedKey] = useState<string>(store.sessions[0]?.key || '');
  const [sessionSearch, setSessionSearch] = useState('');
  const [sessionVisibleCount, setSessionVisibleCount] = useState(20);
  const [newPinned, setNewPinned] = useState('');
  const [gmSearch, setGmSearch] = useState('');
  const [gmDebouncedSearch, setGmDebouncedSearch] = useState('');
  const [gmPage, setGmPage] = useState(1);
  const [gmPages, setGmPages] = useState(1);
  const [gmMatched, setGmMatched] = useState(0);
  const [gmTotals, setGmTotals] = useState<GroupMemoryTotals>({
    facts: 0,
    source_linked: 0,
    archived: 0,
    pending_review: 0,
    historical_summaries: 0,
  });
  const [gmLegacySummary, setGmLegacySummary] = useState('');
  const [gmCollapsed, setGmCollapsed] = useState(false);
  const [pinCollapsed, setPinCollapsed] = useState(false);

  const groupOptions =
    store.controlGroups.length > 0
      ? store.controlGroups
      : isProd
      ? []
      : [
          { id: '104829101', name: '示例开发群 (104829101)' },
        ];
  const [selectedGroup, setSelectedGroup] = useState(groupOptions[0]?.id || '');
  const [groupFacts, setGroupFacts] = useState<GroupFactRow[]>([]);
  const [gmLoading, setGmLoading] = useState(isProd);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setGmDebouncedSearch(gmSearch.trim());
    }, 250);
    return () => window.clearTimeout(t);
  }, [gmSearch]);

  useEffect(() => {
    setGmPage(1);
  }, [selectedGroup, gmDebouncedSearch]);

  useEffect(() => {
    setSessionVisibleCount(20);
  }, [sessionSearch]);

  useEffect(() => {
    if (!selectedKey && store.sessions.length > 0) {
      setSelectedKey(store.sessions[0].key);
    }
  }, [selectedKey, store.sessions]);

  useEffect(() => {
    if (!selectedGroup && groupOptions.length > 0) {
      setSelectedGroup(groupOptions[0].id);
    }
  }, [selectedGroup, groupOptions]);

  const filteredSessions = sessionSearch.trim()
    ? store.sessions.filter((s) => s.label.toLowerCase().includes(sessionSearch.trim().toLowerCase()))
    : store.sessions;
  const visibleSessions = filteredSessions.slice(0, sessionVisibleCount);
  const remainingSessions = Math.max(0, filteredSessions.length - visibleSessions.length);
  const realSessionTotal = store.sessionsTotal || store.sessions.length;

  const activeSession =
    store.sessions.find((s) => s.key === selectedKey) || store.sessions[0];

  useEffect(() => {
    if (activeSession?.key && store.backendLive) {
      void store.loadSessionDetail(activeSession.key);
    }
  }, [activeSession?.key, store.backendLive, store.loadSessionDetail]);

  useEffect(() => {
    if (!store.backendLive || !selectedGroup) {
      setGmLoading(false);
      return;
    }
    let cancelled = false;
    setGmLoading(true);
    const params = new URLSearchParams({ page: String(gmPage) });
    if (gmDebouncedSearch) params.set('q', gmDebouncedSearch);
    apiFetch<{
      page?: number;
      pages?: number;
      matched?: number;
      legacy_summary?: string;
      totals?: Partial<GroupMemoryTotals>;
      rows?: Array<{ topic?: string; text?: string; ts?: number | null; status?: string; sources?: number }>;
    }>(
      `/admin/api/bot/group-memory/${encodeURIComponent(selectedGroup)}?${params.toString()}`,
    )
      .then((res) => {
        if (!cancelled) {
          setGmPages(Math.max(1, Number(res?.pages || 1)));
          setGmMatched(Number(res?.matched ?? (res?.rows?.length || 0)));
          setGmLegacySummary(String(res?.legacy_summary || ''));
          setGmTotals({
            facts: Number(res?.totals?.facts ?? 0),
            source_linked: Number(res?.totals?.source_linked ?? 0),
            archived: Number(res?.totals?.archived ?? 0),
            pending_review: Number(res?.totals?.pending_review ?? 0),
            historical_summaries: Number(res?.totals?.historical_summaries ?? 0),
          });
          setGroupFacts(
            Array.isArray(res?.rows)
              ? res.rows.map((r) => ({
                  tag: r.topic || '群记忆',
                  body: r.text || '',
                  time: r.ts ? formatRelativeTime(r.ts) : '已归档',
                  status: r.status,
                  sources: r.sources,
                }))
              : [],
          );
        }
      })
      .catch(() => {
        if (!cancelled) {
          setGroupFacts([]);
          setGmPages(1);
          setGmMatched(0);
        }
      })
      .finally(() => {
        if (!cancelled) setGmLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [store.backendLive, selectedGroup, gmPage, gmDebouncedSearch]);

  const handleAddPinned = () => {
    const val = newPinned.trim();
    if (!val) return;
    void store.addPinnedMemory(val);
    setNewPinned('');
  };

  const handleRebuildMemory = async () => {
    if (store.backendLive) {
      try {
        await apiFetch('/admin/api/bot/memories/rebuild', {
          method: 'POST',
          body: { key: `group-${selectedGroup}`, kind: 'group' },
          csrf: false,
        });
        store.pushToast('已提交群长期记忆整理任务', 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '触发整理失败', 'err');
        return;
      }
    }
    store.pushToast('已触发后台群长期记忆增量整理', 'ok');
  };

  const totalTurns = store.sessions.reduce((acc, s) => acc + s.turns, 0);

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="SEC-05"
        enTitle="Archive"
        variant="archive"
        title="记忆管理与会话档案"
        subtitle="左侧筛选私聊或群聊会话，右侧审阅上下文轨迹；下方维护最高优先级置顶记忆与群长期摘要。"
      />

      {/* Master-Detail Split — Equal Height Cards, List Stretches Until Overflow */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
        <ChamferCard curveAccent className="lg:col-span-4 p-4 flex flex-col gap-3 min-h-[420px] lg:h-[580px]">
          <div className="flex-1 min-h-0 flex flex-col gap-2.5">
            <div className="flex items-center justify-between gap-2 px-1 shrink-0">
              <span className="font-mono text-[10.5px] font-bold tracking-[0.14em] text-ink-muted">
                SESSIONS · 会话目录 ({realSessionTotal})
              </span>
              {sessionSearch.trim() ? (
                <span className="font-mono text-[10px] text-primary">
                  匹配 {filteredSessions.length} / {realSessionTotal}
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian shrink-0">
              <Search className="w-3.5 h-3.5 text-ink-muted shrink-0" />
              <input
                type="search"
                value={sessionSearch}
                onChange={(e) => setSessionSearch(e.target.value)}
                placeholder="筛选会话…"
                className="flex-1 bg-transparent text-xs text-ink dark:text-surface-lowest focus:outline-none"
              />
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto pr-1 space-y-2">
              {!store.initialLoaded && store.sessions.length === 0 ? (
                <div className="py-10 text-center font-mono text-xs text-ink-muted">正在加载会话目录…</div>
              ) : visibleSessions.length === 0 ? (
                <div className="py-10 text-center font-mono text-xs text-ink-muted">暂无会话记录</div>
              ) : (
                <>
                  {visibleSessions.map((s) => {
                    const on = s.key === activeSession?.key;
                    return (
                      <button
                        key={s.key}
                        type="button"
                        onClick={() => setSelectedKey(s.key)}
                        className={`w-full text-left p-3 rounded-sm border chamfer-sm transition-all ${
                          on
                            ? 'bg-primary text-on-primary border-primary shadow-monolith'
                            : 'bg-surface-low/80 dark:bg-obsidian border-primary/15 dark:border-outline/25 text-ink dark:text-surface-lowest hover:border-primary/60'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold truncate">{s.label}</span>
                          <span
                            className={`font-mono text-[9.5px] font-bold px-1.5 py-0.5 rounded-sm shrink-0 ${
                              on
                                ? 'bg-on-primary/20 text-on-primary'
                                : 'bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft text-primary'
                            }`}
                          >
                            {s.channel}
                          </span>
                        </div>
                        <div className={`font-mono text-[10px] mt-1 ${on ? 'text-on-primary/80' : 'text-ink-muted'}`}>
                          {s.turns} 轮 · 更新于 {s.updated}
                        </div>
                      </button>
                    );
                  })}
                  {remainingSessions > 0 ? (
                    <button
                      type="button"
                      onClick={() => setSessionVisibleCount((c) => c + 20)}
                      className="w-full py-2 rounded-sm border border-dashed border-primary/40 bg-primary-soft/40 dark:bg-primary/10 text-primary dark:text-secondary-bright font-mono text-[11px] font-semibold hover:bg-primary-soft/70 transition-colors"
                    >
                      加载更多会话（剩余 {remainingSessions} 条）
                    </button>
                  ) : null}
                </>
              )}
            </div>
          </div>

          {/* Grounding Archive Index Card pinned to bottom */}
          <div className="rounded-sm bg-obsidian text-on-primary p-3.5 space-y-2 shrink-0">
            <div className="flex items-center justify-between font-mono text-[10px] text-secondary-bright">
              <span>ARCHIVE INDEX // VECTOR</span>
              <span>{realSessionTotal} SESSIONS</span>
            </div>
            <div className="grid grid-cols-2 gap-2 font-mono text-xs pt-1">
              <div>
                <div className="text-[10px] text-outline-soft/75">总归档轮次</div>
                <div className="font-bold">{totalTurns} TURNS</div>
              </div>
              <div>
                <div className="text-[10px] text-outline-soft/75">置顶记忆</div>
                <div className="font-bold">{store.pinnedMemories.length} ITEMS</div>
              </div>
            </div>
          </div>
        </ChamferCard>

        <ChamferCard crosshair curveAccent className="lg:col-span-8 p-5 flex flex-col gap-3.5 min-h-[420px] lg:h-[580px]">
          <div className="flex items-center justify-between gap-2 shrink-0">
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
              对话轨迹 · {activeSession?.label || '未选择会话'}
            </h3>
            <span className="font-mono text-[10px] text-ink-muted">
              {activeSession?.turns ?? 0} TURNS
            </span>
          </div>

          {activeSession?.summary ? (
            <div className="p-3 rounded-sm bg-primary-soft/70 dark:bg-primary/15 border-l-2 border-primary text-xs text-ink dark:text-surface-lowest leading-relaxed shrink-0">
              <strong className="font-mono text-[10px] text-primary dark:text-secondary-bright block mb-1">
                CONTEXT SUMMARY · 长期摘要
              </strong>
              {activeSession.summary}
            </div>
          ) : null}

          <div className="flex-1 min-h-0 relative pl-4 border-l border-primary/25 space-y-3 overflow-y-auto pr-1">
            {activeSession?.messages.map((m, i) => (
              <div
                key={i}
                className="relative p-3 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-primary/15 dark:border-outline/25 text-xs"
              >
                <span
                  aria-hidden="true"
                  className={`absolute -left-[21px] top-4 w-2 h-2 rotate-45 ${
                    m.role === 'bot' ? 'bg-primary' : 'bg-obsidian dark:bg-surface-lowest'
                  }`}
                />
                <div className="flex items-center justify-between font-mono text-[10px] mb-1">
                  <span
                    className={`font-bold px-1.5 py-0.5 rounded-sm ${
                      m.role === 'bot'
                        ? 'bg-primary text-on-primary'
                        : 'bg-obsidian text-on-primary dark:bg-surface-lowest dark:text-obsidian'
                    }`}
                  >
                    {m.role === 'bot' ? '清漪' : '用户'}
                  </span>
                  <span className="text-ink-muted">{m.time}</span>
                </div>
                <p className="text-ink dark:text-surface-lowest leading-relaxed">{m.text}</p>
              </div>
            ))}
          </div>
        </ChamferCard>
      </div>

      {/* Pinned Memory & Group Memory */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <ChamferCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                自定义置顶记忆 · PINNED MEMORY ({store.pinnedMemories.length})
              </h3>
              <p className="text-xs text-ink-muted mt-0.5">
                优先级最高，原样注入提示词，不会被自动人格整理覆盖。
              </p>
            </div>
            <button
              type="button"
              onClick={() => setPinCollapsed((c) => !c)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary"
            >
              {pinCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
              <span>{pinCollapsed ? '展开' : '折叠'}</span>
            </button>
          </div>
          {!pinCollapsed ? (
            <>
              <div className="flex gap-2">
                <textarea
                  rows={2}
                  value={newPinned}
                  onChange={(e) => setNewPinned(e.target.value)}
                  placeholder="输入必须严格遵守的长期约定…"
                  className="flex-1 p-2.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
                />
                <button
                  type="button"
                  onClick={handleAddPinned}
                  className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold self-start whitespace-nowrap"
                >
                  写入记忆
                </button>
              </div>
              <div className="space-y-2 max-h-[300px] overflow-y-auto pr-1">
                {store.pinnedMemories.length === 0 ? (
                  <div className="py-6 text-center font-mono text-xs text-ink-muted">
                    {store.initialLoaded ? '暂无自定义置顶记忆' : '正在加载…'}
                  </div>
                ) : (
                  store.pinnedMemories.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-start justify-between gap-3 p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 text-xs"
                    >
                      <span className="text-ink dark:text-surface-lowest leading-relaxed">{item.text}</span>
                      <button
                        type="button"
                        onClick={() => void store.removePinnedMemory(item.id)}
                        className="text-ink-muted hover:text-crimson shrink-0"
                        aria-label="删除置顶记忆"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </>
          ) : null}
        </ChamferCard>

        <ChamferCard className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                群长期记忆 · GROUP MEMORY（共 {gmTotals.facts} 条{gmDebouncedSearch ? ` · 匹配 ${gmMatched} 条` : ''}）
              </h3>
              {gmTotals.facts > 0 ? (
                <div className="flex flex-wrap gap-2 font-mono text-[10px] text-ink-muted mt-1">
                  <span>有源证据 {gmTotals.source_linked}</span>
                  <span>·</span>
                  <span>待复核 {gmTotals.pending_review}</span>
                  <span>·</span>
                  <span>历史摘要 {gmTotals.historical_summaries}</span>
                </div>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleRebuildMemory()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold"
              >
                <RefreshCw className="w-3 h-3" />
                <span>整理近期消息</span>
              </button>
              <button
                type="button"
                onClick={() => setGmCollapsed((c) => !c)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary"
              >
                {gmCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
                <span>{gmCollapsed ? '展开' : '折叠'}</span>
              </button>
            </div>
          </div>
          {!gmCollapsed ? (
            <>
              <div className="flex flex-wrap gap-2">
                <select
                  value={selectedGroup}
                  onChange={(e) => setSelectedGroup(e.target.value)}
                  className="px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
                >
                  {groupOptions.length === 0 ? (
                    <option value="">暂无已接入群聊</option>
                  ) : (
                    groupOptions.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))
                  )}
                </select>
                <div className="flex-1 flex items-center gap-1.5 px-2.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian min-w-[160px]">
                  <Search className="w-3.5 h-3.5 text-ink-muted shrink-0" />
                  <input
                    type="search"
                    value={gmSearch}
                    onChange={(e) => setGmSearch(e.target.value)}
                    placeholder="检索群话题条目（服务端全库检索）…"
                    className="flex-1 bg-transparent py-1.5 text-xs text-ink dark:text-surface-lowest focus:outline-none"
                  />
                </div>
              </div>
              <div className="space-y-2 text-xs max-h-[320px] overflow-y-auto pr-1">
                {gmLoading ? (
                  <div className="py-6 text-center font-mono text-xs text-ink-muted">正在加载群长期记忆…</div>
                ) : groupFacts.length === 0 && gmLegacySummary ? (
                  <div className="p-3 rounded-sm bg-primary-soft/50 dark:bg-primary/10 border border-primary/20">
                    <div className="font-mono text-[10px] text-primary font-bold mb-1">LEGACY SUMMARY · 历史群摘要</div>
                    <p className="text-ink dark:text-surface-lowest leading-relaxed whitespace-pre-wrap">{gmLegacySummary}</p>
                  </div>
                ) : groupFacts.length === 0 ? (
                  <div className="py-6 text-center font-mono text-xs text-ink-muted">当前群聊暂无归档记忆条目</div>
                ) : (
                  groupFacts.map((fact, idx) => (
                    <div
                      key={`${gmPage}-${idx}`}
                      className="p-3 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25"
                    >
                      <div className="flex items-center justify-between font-mono text-[10px] mb-1">
                        <span className="text-primary font-bold">#{fact.tag}</span>
                        <span className="text-ink-muted">{fact.time}</span>
                      </div>
                      <p className="text-ink dark:text-surface-lowest">{fact.body}</p>
                    </div>
                  ))
                )}
              </div>
              {gmMatched > 0 || gmPages > 1 ? (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-outline-soft/60 dark:border-outline/20 font-mono text-[11px] text-ink-muted">
                  <span>
                    第 {gmPage} / {gmPages} 页 · 本页 {groupFacts.length} 条 · 共 {gmMatched} 条
                  </span>
                  {gmPages > 1 ? (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={gmPage <= 1 || gmLoading}
                        onClick={() => setGmPage((p) => Math.max(1, p - 1))}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest disabled:opacity-40 hover:border-primary"
                      >
                        <ChevronLeft className="w-3.5 h-3.5" />
                        <span>上一页</span>
                      </button>
                      <button
                        type="button"
                        disabled={gmPage >= gmPages || gmLoading}
                        onClick={() => setGmPage((p) => Math.min(gmPages, p + 1))}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest disabled:opacity-40 hover:border-primary"
                      >
                        <span>下一页</span>
                        <ChevronRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </>
          ) : null}
        </ChamferCard>
      </div>
    </div>
  );
};
