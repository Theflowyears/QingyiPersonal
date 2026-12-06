import React, { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, Download, Search } from 'lucide-react';
import { apiFetch, getBootConfig } from '../api/client';
import { VISITS_DATA } from '../data/mockData';
import { ChamferCard, PageBanner } from '../components/SanctumDecor';
import { SvgLineChart } from '../components/SvgLineChart';

export interface VisitsPageProps {
  readonly className?: string;
}

interface VisitRow {
  readonly time: string;
  readonly ip: string;
  readonly path: string;
  readonly ua: string;
  readonly bot: string;
  readonly loc: string;
}

interface VisitsState {
  readonly total: number;
  readonly uniqueIps: number;
  readonly today: number;
  readonly locations: number;
  readonly ignored: number;
  readonly lifetimeRange: string;
  readonly labels: readonly string[];
  readonly values: readonly number[];
  readonly rows: readonly VisitRow[];
}

export const VisitsPage: React.FC<VisitsPageProps> = ({ className = '' }) => {
  const isProd = getBootConfig().production;
  const [loading, setLoading] = useState(isProd);
  const [logSearch, setLogSearch] = useState('');
  const [logsCollapsed, setLogsCollapsed] = useState(false);

  const [data, setData] = useState<VisitsState>(
    isProd
      ? {
          total: 0,
          uniqueIps: 0,
          today: 0,
          locations: 0,
          ignored: 0,
          lifetimeRange: '',
          labels: [],
          values: [],
          rows: [],
        }
      : {
          total: VISITS_DATA.total,
          uniqueIps: VISITS_DATA.uniqueIps,
          today: VISITS_DATA.today,
          locations: VISITS_DATA.locations,
          ignored: 0,
          lifetimeRange: '',
          labels: VISITS_DATA.labels,
          values: VISITS_DATA.values,
          rows: VISITS_DATA.rows.map((r) => ({ ...r, bot: '' })),
        },
  );

  useEffect(() => {
    let cancelled = false;
    apiFetch<{
      ok?: boolean;
      stats?: {
        lifetime?: number;
        total?: number;
        unique_ips?: number;
        today?: number;
        locations?: number;
        ignored?: number;
        lifetime_since?: string | null;
        lifetime_until?: string | null;
      };
      trend?: { labels?: string[]; values?: number[] };
      rows?: Array<{ time?: string; ip?: string; path?: string; ua?: string; bot?: string; location?: string }>;
    }>('/admin/api/visits', { redirectOn401: false })
      .then((res) => {
        if (cancelled || !res?.ok) return;
        const since = res.stats?.lifetime_since || '';
        const until = res.stats?.lifetime_until || '';
        setData({
          total: Number(res.stats?.lifetime ?? res.stats?.total ?? 0),
          uniqueIps: Number(res.stats?.unique_ips ?? 0),
          today: Number(res.stats?.today ?? 0),
          locations: Number(res.stats?.locations ?? 0),
          ignored: Number(res.stats?.ignored ?? 0),
          lifetimeRange: since && until ? `${since} ~ ${until}` : '',
          labels: Array.isArray(res.trend?.labels) ? res.trend.labels : [],
          values: Array.isArray(res.trend?.values) ? res.trend.values : [],
          rows: Array.isArray(res.rows)
            ? res.rows.map((r) => ({
                time: r.time || '-',
                ip: r.ip || '-',
                path: r.path || '/',
                ua: r.ua || '普通浏览器',
                bot: r.bot || '',
                loc: r.location || '',
              }))
            : [],
        });
      })
      .catch(() => {
        // standalone offline Vite preview keeps defaults
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const peak = data.values.length ? Math.max(...data.values) : 0;
  const total7d = data.values.reduce((a, b) => a + b, 0);

  const pathBreakdown = useMemo(() => {
    if (!data.rows.length) return [];
    const counts = new Map<string, number>();
    for (const r of data.rows) {
      const k = r.path || '/';
      counts.set(k, (counts.get(k) || 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5)
      .map(([name, cnt]) => ({
        name,
        cnt,
        pct: Math.round((cnt / data.rows.length) * 100),
      }));
  }, [data.rows]);

  const clientBreakdown = useMemo(() => {
    if (!data.rows.length) return [];
    const counts = new Map<string, number>();
    for (const r of data.rows) {
      const k = r.bot ? `Bot · ${r.bot}` : r.ua || '普通浏览器';
      counts.set(k, (counts.get(k) || 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4)
      .map(([name, cnt]) => ({
        name,
        cnt,
        pct: Math.round((cnt / data.rows.length) * 100),
      }));
  }, [data.rows]);

  const filteredRows = useMemo(() => {
    const q = logSearch.trim().toLowerCase();
    if (!q) return data.rows;
    return data.rows.filter(
      (r) =>
        r.ip.toLowerCase().includes(q) ||
        r.path.toLowerCase().includes(q) ||
        r.ua.toLowerCase().includes(q) ||
        r.loc.toLowerCase().includes(q),
    );
  }, [data.rows, logSearch]);

  return (
    <div className={`animate-page-reveal space-y-6 ${className}`}>
      <PageBanner
        secCode="SEC-10"
        enTitle="Analytics"
        variant="archive"
        title="访客分析与七日趋势"
        subtitle="站点页面访问量、近 30 天独立 IP 分布与真实动态坐标轴趋势曲线（同 IP 60 秒去重）。"
        right={
          <a
            href="/admin/export.csv"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-primary/25 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary"
          >
            <Download className="w-3.5 h-3.5" />
            <span>导出 CSV</span>
          </a>
        }
      />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <div className="rounded-md klein-monolith text-on-primary p-5 shadow-monolith">
          <div className="font-mono text-[10px] tracking-[0.14em] text-on-primary/80">01 // TOTAL</div>
          <div className="font-mono text-3xl font-bold mt-2 tabular-nums">
            {loading ? '--' : data.total.toLocaleString()}
          </div>
          <div className="text-[11px] text-on-primary/80 mt-1">
            {data.lifetimeRange || '累计访问（跨保留期）'}
          </div>
        </div>
        <ChamferCard chamfer className="p-5">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">02 // UNIQUE IP</div>
          <div className="font-mono text-3xl font-bold text-ink dark:text-surface-lowest mt-2 tabular-nums">
            {loading ? '--' : data.uniqueIps.toLocaleString()}
          </div>
          <div className="text-[11px] text-ink-muted mt-1">近 30 天不同 IP</div>
        </ChamferCard>
        <ChamferCard chamfer className="p-5">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">03 // TODAY</div>
          <div className="font-mono text-3xl font-bold text-emerald mt-2 tabular-nums">
            {loading ? '--' : data.today.toLocaleString()}
          </div>
          <div className="text-[11px] text-ink-muted mt-1">滚动 24 小时访问</div>
        </ChamferCard>
        <ChamferCard chamfer className="p-5">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">04 // SHARED LOC</div>
          <div className="font-mono text-3xl font-bold text-primary dark:text-secondary-bright mt-2 tabular-nums">
            {loading ? '--' : data.locations.toLocaleString()}
          </div>
          <div className="text-[11px] text-ink-muted mt-1">
            已过滤机器人 {data.ignored.toLocaleString()} 次
          </div>
        </ChamferCard>
      </div>

      <ChamferCard crosshair className="p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
            近七日访问曲线 · DAILY VISITS
          </h3>
          <span className="font-mono text-xs text-primary dark:text-secondary-bright font-semibold">
            {loading ? '正在加载趋势数据…' : `7日共 ${total7d.toLocaleString()} 次 · 峰值 ${peak.toLocaleString()} 次`}
          </span>
        </div>
        {loading ? (
          <div className="h-[240px] rounded-sm bg-primary/5 animate-pulse" />
        ) : (
          <SvgLineChart labels={data.labels} values={data.values} />
        )}
      </ChamferCard>

      {/* Fixed Equal Height 4:8 Split with Internal Scroll + Zero Vertical Text Wrapping */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
        <ChamferCard crosshair curveAccent className="lg:col-span-4 p-5 flex flex-col justify-between gap-5 lg:h-[420px]">
          <div className="space-y-5 overflow-y-auto pr-1">
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                  热门访问路径 · TOP PATHS
                </h3>
                <span className="font-mono text-[10px] text-ink-muted">近期 {data.rows.length} 条</span>
              </div>
              {loading ? (
                <div className="h-24 rounded-sm bg-primary/5 animate-pulse" />
              ) : pathBreakdown.length === 0 ? (
                <div className="text-xs font-mono text-ink-muted">暂无路径数据</div>
              ) : (
                pathBreakdown.map((row) => (
                  <div key={row.name} className="space-y-1">
                    <div className="flex justify-between gap-2 text-xs">
                      <span className="font-mono text-ink dark:text-surface-lowest truncate">{row.name}</span>
                      <span className="font-mono font-bold text-primary dark:text-secondary-bright shrink-0">
                        {row.cnt} ({row.pct}%)
                      </span>
                    </div>
                    <div className="h-1.5 bg-surface-mid dark:bg-obsidian rounded-sm overflow-hidden">
                      <div className="h-full bg-gradient-to-r from-primary to-secondary-bright" style={{ width: `${row.pct}%` }} />
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="space-y-3 pt-4 border-t border-primary/10 dark:border-outline/25">
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                客户端类型分布 · CLIENTS
              </h3>
              {clientBreakdown.map((row) => (
                <div key={row.name} className="space-y-1">
                  <div className="flex justify-between gap-2 text-xs">
                    <span className="text-ink-secondary dark:text-outline-soft truncate">{row.name}</span>
                    <span className="font-mono font-bold text-ink dark:text-surface-lowest shrink-0">
                      {row.pct}%
                    </span>
                  </div>
                  <div className="h-1.5 bg-surface-mid dark:bg-obsidian rounded-sm overflow-hidden">
                    <div className="h-full bg-primary/75" style={{ width: `${row.pct}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="pt-3 border-t border-primary/10 dark:border-outline/25 flex items-center justify-between font-mono text-[10.5px] text-ink-muted">
            <span>DEDUPE WINDOW: 60S</span>
            <span>IGNORED BOTS: {data.ignored}</span>
          </div>
        </ChamferCard>

        <ChamferCard crosshair className={`lg:col-span-8 p-5 flex flex-col ${logsCollapsed ? '' : 'lg:h-[420px]'}`}>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3 shrink-0">
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
              最近访问明细 · RECENT LOGS ({filteredRows.length})
            </h3>
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian">
                <Search className="w-3.5 h-3.5 text-ink-muted" />
                <input
                  type="search"
                  value={logSearch}
                  onChange={(e) => setLogSearch(e.target.value)}
                  placeholder="搜 IP / 路径…"
                  className="bg-transparent text-xs text-ink dark:text-surface-lowest focus:outline-none w-32"
                />
              </div>
              <button
                type="button"
                onClick={() => setLogsCollapsed((c) => !c)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary"
              >
                {logsCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
                <span>{logsCollapsed ? '展开' : '折叠'}</span>
              </button>
            </div>
          </div>

          {!logsCollapsed ? (
            <div className="flex-1 overflow-auto border border-primary/10 dark:border-outline/25 rounded-sm">
              <table className="w-full min-w-[560px] text-left border-collapse text-xs">
                <thead className="sticky top-0 z-10 bg-surface-low dark:bg-obsidian">
                  <tr className="border-b border-primary/15 dark:border-outline/30 font-mono text-[10px] tracking-wider text-ink-muted uppercase">
                    <th className="py-2.5 px-3 whitespace-nowrap">时间</th>
                    <th className="py-2.5 px-3 whitespace-nowrap">IP</th>
                    <th className="py-2.5 px-3 whitespace-nowrap">路径</th>
                    <th className="py-2.5 px-3 whitespace-nowrap">客户端</th>
                    <th className="py-2.5 px-3 text-right whitespace-nowrap">位置</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-primary/10 dark:divide-outline/20 bg-surface-lowest/60 dark:bg-obsidian-soft/40">
                  {loading ? (
                    <tr>
                      <td colSpan={5} className="py-10 text-center font-mono text-ink-muted">
                        正在加载访问明细…
                      </td>
                    </tr>
                  ) : filteredRows.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-10 text-center font-mono text-ink-muted">
                        暂无访问记录
                      </td>
                    </tr>
                  ) : (
                    filteredRows.map((r, i) => (
                      <tr key={i} className="hover:bg-primary-soft/30 dark:hover:bg-obsidian/60">
                        <td className="py-2 px-3 font-mono text-ink-muted whitespace-nowrap">{r.time}</td>
                        <td className="py-2 px-3 font-mono text-ink dark:text-surface-lowest whitespace-nowrap">{r.ip}</td>
                        <td className="py-2 px-3 font-mono text-primary dark:text-secondary-bright max-w-[200px] truncate" title={r.path}>
                          {r.path}
                        </td>
                        <td className="py-2 px-3 whitespace-nowrap">
                          <span className="inline-block px-2 py-0.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/70 dark:border-outline/30 text-[11px] text-ink-secondary dark:text-outline-soft">
                            {r.bot ? `Bot: ${r.bot}` : r.ua}
                          </span>
                        </td>
                        <td className="py-2 px-3 text-right text-ink-muted whitespace-nowrap">
                          {r.loc || '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          ) : null}
        </ChamferCard>
      </div>
    </div>
  );
};
