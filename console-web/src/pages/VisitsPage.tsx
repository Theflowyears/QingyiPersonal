import React, { useEffect, useMemo, useState } from 'react';
import { Download } from 'lucide-react';
import { apiFetch } from '../api/client';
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
  readonly loc: string;
}

interface VisitsState {
  readonly total: number;
  readonly uniqueIps: number;
  readonly today: number;
  readonly locations: number;
  readonly labels: readonly string[];
  readonly values: readonly number[];
  readonly rows: readonly VisitRow[];
}

export const VisitsPage: React.FC<VisitsPageProps> = ({ className = '' }) => {
  const [data, setData] = useState<VisitsState>({
    total: VISITS_DATA.total,
    uniqueIps: VISITS_DATA.uniqueIps,
    today: VISITS_DATA.today,
    locations: VISITS_DATA.locations,
    labels: VISITS_DATA.labels,
    values: VISITS_DATA.values,
    rows: VISITS_DATA.rows,
  });

  useEffect(() => {
    let cancelled = false;
    apiFetch<{
      ok?: boolean;
      stats?: { lifetime?: number; total?: number; unique_ips?: number; today?: number; locations?: number };
      trend?: { labels?: string[]; values?: number[] };
      rows?: Array<{ time?: string; ip?: string; path?: string; ua?: string; location?: string }>;
    }>('/admin/api/visits', { redirectOn401: false })
      .then((res) => {
        if (cancelled || !res?.ok) return;
        setData({
          total: Number(res.stats?.lifetime ?? res.stats?.total ?? 0),
          uniqueIps: Number(res.stats?.unique_ips ?? 0),
          today: Number(res.stats?.today ?? 0),
          locations: Number(res.stats?.locations ?? 0),
          labels: res.trend?.labels && res.trend.labels.length ? res.trend.labels : ['Day 1'],
          values: res.trend?.values && res.trend.values.length ? res.trend.values : [0],
          rows: Array.isArray(res.rows)
            ? res.rows.slice(0, 20).map((r) => ({
                time: r.time || '-',
                ip: r.ip || '-',
                path: r.path || '/',
                ua: r.ua || '-',
                loc: r.location || '-',
              }))
            : [],
        });
      })
      .catch(() => {
        // offline Vite preview retains default data
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const peak = data.values.length ? Math.max(...data.values) : 0;
  const total7d = data.values.reduce((a, b) => a + b, 0);

  const breakdown = useMemo(() => {
    if (!data.rows.length) {
      return [
        { name: '暂无访问记录', pct: 0 },
      ];
    }
    const counts = new Map<string, number>();
    for (const r of data.rows) {
      const key = r.loc && r.loc !== '-' ? r.loc : r.ua.split(' ')[0] || '直连终端';
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4)
      .map(([name, cnt]) => ({
        name,
        pct: Math.round((cnt / data.rows.length) * 100),
      }));
  }, [data.rows]);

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
          <div className="font-mono text-3xl font-bold mt-2 tabular-nums">{data.total.toLocaleString()}</div>
          <div className="text-[11px] text-on-primary/80 mt-1">累计访问（跨保留期）</div>
        </div>
        <ChamferCard chamfer className="p-5">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">02 // UNIQUE IP</div>
          <div className="font-mono text-3xl font-bold text-ink dark:text-surface-lowest mt-2 tabular-nums">
            {data.uniqueIps}
          </div>
          <div className="text-[11px] text-ink-muted mt-1">近 30 天不同 IP</div>
        </ChamferCard>
        <ChamferCard chamfer className="p-5">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">03 // TODAY</div>
          <div className="font-mono text-3xl font-bold text-emerald mt-2 tabular-nums">
            {data.today}
          </div>
          <div className="text-[11px] text-ink-muted mt-1">滚动 24 小时访问</div>
        </ChamferCard>
        <ChamferCard chamfer className="p-5">
          <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">04 // SHARED LOC</div>
          <div className="font-mono text-3xl font-bold text-primary dark:text-secondary-bright mt-2 tabular-nums">
            {data.locations}
          </div>
          <div className="text-[11px] text-ink-muted mt-1">主动共享位置记录</div>
        </ChamferCard>
      </div>

      <ChamferCard crosshair className="p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
            近七日访问曲线 · DAILY VISITS
          </h3>
          <span className="font-mono text-xs text-primary dark:text-secondary-bright font-semibold">
            7日共 {total7d} 次 · 峰值 {peak} 次
          </span>
        </div>
        <SvgLineChart labels={data.labels} values={data.values} />
      </ChamferCard>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
        <ChamferCard crosshair curveAccent className="lg:col-span-4 p-5 space-y-4">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
            地域与终端分布 · BREAKDOWN
          </h3>
          {breakdown.map((row) => (
            <div key={row.name} className="space-y-1">
              <div className="flex justify-between text-xs">
                <span className="text-ink-secondary dark:text-outline-soft truncate pr-2">{row.name}</span>
                <span className="font-mono font-bold text-primary dark:text-secondary-bright shrink-0">{row.pct}%</span>
              </div>
              <div className="h-1.5 bg-surface-mid dark:bg-obsidian rounded-sm overflow-hidden">
                <div className="h-full bg-gradient-to-r from-primary to-secondary-bright" style={{ width: `${row.pct}%` }} />
              </div>
            </div>
          ))}
        </ChamferCard>

        <ChamferCard crosshair className="lg:col-span-8 p-5">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-3">
            最近访问明细 · RECENT LOGS
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-primary/15 dark:border-outline/30 font-mono text-[10px] tracking-wider text-ink-muted uppercase">
                  <th className="py-2 pr-4">时间</th>
                  <th className="py-2 pr-4">IP</th>
                  <th className="py-2 pr-4">路径</th>
                  <th className="py-2 pr-4">客户端</th>
                  <th className="py-2 text-right">位置</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-primary/10 dark:divide-outline/20">
                {data.rows.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-6 text-center font-mono text-ink-muted">
                      暂无访问记录
                    </td>
                  </tr>
                ) : (
                  data.rows.map((r, i) => (
                    <tr key={i}>
                      <td className="py-2.5 pr-4 font-mono text-ink-muted whitespace-nowrap">{r.time}</td>
                      <td className="py-2.5 pr-4 font-mono text-ink dark:text-surface-lowest whitespace-nowrap">{r.ip}</td>
                      <td className="py-2.5 pr-4 font-mono text-primary dark:text-secondary-bright">{r.path}</td>
                      <td className="py-2.5 pr-4 text-ink-secondary dark:text-outline-soft">{r.ua}</td>
                      <td className="py-2.5 text-right text-ink dark:text-surface-lowest">{r.loc}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </ChamferCard>
      </div>
    </div>
  );
};
