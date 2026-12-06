import React from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, RefreshCw } from 'lucide-react';
import { type ClusterSummary } from '../hooks/useConsoleStore';
import { ChamferCard, SacredHexBadge, SectionHeader } from './SanctumDecor';

export interface ClusterTopologyDeckProps {
  readonly cluster: ClusterSummary;
  readonly loading?: boolean;
  readonly onProbe: () => void;
}

export const ClusterTopologyDeck: React.FC<ClusterTopologyDeckProps> = ({
  cluster,
  loading = false,
  onProbe,
}) => {
  const nodes = cluster.nodes;
  const gridCols =
    nodes.length <= 1
      ? 'grid-cols-1'
      : nodes.length === 2
      ? 'grid-cols-1 md:grid-cols-2'
      : 'grid-cols-1 md:grid-cols-3';

  return (
    <section aria-label="运行节点与拓扑状态">
      <SectionHeader
        index="02"
        title="运行节点与拓扑状态"
        enCode="NODE & TOPOLOGY"
        right={
          <div className="flex items-center gap-2 flex-wrap">
            {cluster.available ? (
              <span className="font-mono text-[10.5px] font-semibold tracking-wider px-2.5 py-1 rounded-sm border border-primary/20 dark:border-outline/40 sanctum-glass text-ink-secondary dark:text-outline-soft whitespace-nowrap">
                {cluster.totalCount <= 1
                  ? `SINGLE NODE · ${cluster.onlineCount}/${cluster.totalCount} ONLINE`
                  : `${cluster.state || 'HA'} · EPOCH #${cluster.epoch} · ${cluster.onlineCount}/${cluster.totalCount} ONLINE`}
              </span>
            ) : (
              <span className="font-mono text-[10.5px] tracking-wider px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/30 text-ink-muted whitespace-nowrap">
                {loading ? '正在同步节点状态…' : '默认单机运行'}
              </span>
            )}
            {cluster.maintenance ? (
              <span className="font-mono text-[10px] font-bold px-2 py-1 rounded-sm bg-amber-soft text-amber whitespace-nowrap">
                MAINTENANCE LOCK
              </span>
            ) : null}
            <button
              type="button"
              onClick={onProbe}
              className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold px-2.5 py-1 rounded-sm border border-primary/20 dark:border-outline/40 sanctum-glass text-ink dark:text-surface-lowest hover:border-primary hover:text-primary transition-colors whitespace-nowrap"
            >
              <RefreshCw className="w-3 h-3" />
              <span>刷新状态</span>
            </button>
            <Link
              to="/deployment"
              className="inline-flex items-center gap-1 font-mono text-[11px] font-semibold px-2.5 py-1 rounded-sm bg-primary text-on-primary hover:bg-primary-bright transition-colors whitespace-nowrap"
            >
              <span>部署配置</span>
              <ArrowRight className="w-3 h-3" />
            </Link>
          </div>
        }
      />

      <div className="relative">
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 120"
          preserveAspectRatio="none"
          fill="none"
          className="hidden lg:block pointer-events-none select-none absolute inset-x-4 top-1/2 -translate-y-1/2 h-24 w-[calc(100%-2rem)] text-primary/30 z-0"
        >
          <path
            d="M 20 60 C 200 12, 400 108, 600 60 S 1000 12, 1180 60"
            stroke="currentColor"
            strokeWidth="1.2"
          />
          <path
            d="M 20 60 C 200 108, 400 12, 600 60 S 1000 108, 1180 60"
            stroke="currentColor"
            strokeWidth="0.9"
            strokeDasharray="6 6"
            className="animate-curve-drift"
          />
          <line x1="20" y1="60" x2="1180" y2="60" stroke="currentColor" strokeOpacity="0.4" strokeDasharray="3 5" />
        </svg>

        {loading && nodes.length === 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 relative z-10">
            {[0, 1, 2].map((i) => (
              <ChamferCard key={i} chamfer className="p-5 h-[212px] animate-pulse flex flex-col justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-sm bg-primary/10" />
                  <div className="space-y-2 flex-1">
                    <div className="h-3 w-20 bg-primary/10 rounded-xs" />
                    <div className="h-4 w-32 bg-primary/12 rounded-xs" />
                  </div>
                </div>
                <div className="space-y-2.5">
                  <div className="h-3 w-full bg-primary/8 rounded-xs" />
                  <div className="h-3 w-5/6 bg-primary/8 rounded-xs" />
                  <div className="h-3 w-4/6 bg-primary/8 rounded-xs" />
                </div>
              </ChamferCard>
            ))}
          </div>
        ) : nodes.length === 0 ? (
          <ChamferCard chamfer crosshair className="p-5 relative z-10 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div>
              <div className="font-mono text-[10px] font-bold tracking-[0.14em] text-primary">SINGLE-NODE DEFAULT // SINGLE SERVER</div>
              <div className="text-sm font-bold text-ink dark:text-surface-lowest mt-1">当前为单机 / 单台云服务器运行模式（默认推荐）</div>
              <p className="text-xs text-ink-muted mt-1">一台电脑或一台云服务器即可完整运行。后续需要两台热备或三节点仲裁时，可随时前往部署页自定义扩展。</p>
            </div>
            <Link
              to="/deployment"
              className="shrink-0 inline-flex items-center gap-1.5 font-mono text-xs font-semibold px-3 py-2 rounded-sm border border-primary/30 bg-primary-soft/60 dark:bg-obsidian text-primary hover:bg-primary hover:text-on-primary transition-colors"
            >
              <span>自定义双机 / 三机备援</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </ChamferCard>
        ) : (
          <div className={`grid ${gridCols} gap-4 items-stretch relative z-10`}>
            {nodes.map((node) => {
              const isPrimary = node.role === 'PRIMARY';
              return (
                <ChamferCard
                  key={node.id}
                  chamfer
                  crosshair={isPrimary}
                  curveAccent
                  className={`p-5 flex flex-col justify-between hover:border-primary/70 hover:-translate-y-0.5 transition-all ${
                    isPrimary ? 'border-primary/50 ring-1 ring-primary/20' : ''
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-3">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <SacredHexBadge code={node.id} active={isPrimary} />
                        <div className="min-w-0">
                          <span
                            className={`inline-flex items-center gap-1.5 font-mono text-[9.5px] font-bold tracking-[0.12em] px-1.5 py-0.5 rounded-sm whitespace-nowrap ${
                              isPrimary
                                ? 'bg-obsidian text-on-primary dark:bg-primary-bright'
                                : 'border border-primary/20 bg-primary-soft/60 dark:bg-obsidian text-primary dark:text-secondary-bright'
                            }`}
                          >
                            {isPrimary ? <span className="w-1.5 h-1.5 bg-crimson" /> : null}
                            {node.role} · {node.roleZh}
                          </span>
                          <div className="text-[14px] font-bold text-ink dark:text-surface-lowest truncate mt-1">
                            {node.name}
                          </div>
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        <span
                          className={`inline-flex items-center gap-1 font-mono text-[9.5px] font-bold px-2 py-0.5 rounded-sm ${
                            node.online
                              ? 'bg-emerald-soft text-emerald dark:bg-emerald/20'
                              : 'bg-crimson-soft text-crimson dark:bg-crimson/20'
                          }`}
                        >
                          <span className="w-1.5 h-1.5 rounded-full bg-current" />
                          {node.statusLabel}
                        </span>
                        <div className="font-mono text-[10px] text-ink-muted mt-1">
                          {node.heartbeatAgeSec != null ? `${node.heartbeatAgeSec}s 前上报` : '实时观测'}
                        </div>
                      </div>
                    </div>

                    <div className="font-mono text-[10.5px] text-ink-muted truncate mb-3 pb-2 border-b border-primary/10 dark:border-outline/20">
                      {node.region}
                      {node.uptime ? ` · 运行 ${node.uptime}` : ''}
                    </div>

                    <div className="space-y-1.5">
                      {node.metrics.map((m) => (
                        <div key={m.label} className="flex items-center justify-between gap-2 text-xs">
                          <span className="text-ink-muted truncate">{m.label}</span>
                          <span
                            className={`font-mono font-semibold whitespace-nowrap ${
                              m.ok
                                ? 'text-ink dark:text-surface-lowest'
                                : 'text-amber dark:text-amber'
                            }`}
                          >
                            {m.value}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {node.showHostBars && node.cpu != null && node.ram != null ? (
                    <div className="grid grid-cols-2 gap-3 mt-3.5 pt-3 border-t border-primary/10 dark:border-outline/20">
                      <div>
                        <div className="flex justify-between font-mono text-[10px] text-ink-muted mb-1">
                          <span>CPU</span>
                          <span className="text-ink dark:text-surface-lowest font-semibold">{node.cpu}%</span>
                        </div>
                        <div className="h-1.5 bg-surface-mid/80 dark:bg-obsidian rounded-sm overflow-hidden">
                          <div
                            className="h-full bg-gradient-to-r from-primary to-primary-bright transition-all duration-300"
                            style={{ width: `${node.cpu}%` }}
                          />
                        </div>
                      </div>
                      <div>
                        <div className="flex justify-between font-mono text-[10px] text-ink-muted mb-1">
                          <span>RAM</span>
                          <span className="text-ink dark:text-surface-lowest font-semibold">{node.ram}%</span>
                        </div>
                        <div className="h-1.5 bg-surface-mid/80 dark:bg-obsidian rounded-sm overflow-hidden">
                          <div
                            className="h-full bg-gradient-to-r from-secondary to-secondary-bright transition-all duration-300"
                            style={{ width: `${node.ram}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  ) : null}
                </ChamferCard>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
};
