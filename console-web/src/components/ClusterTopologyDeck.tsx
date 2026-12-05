import React from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, RefreshCw } from 'lucide-react';
import { type ClusterNode } from '../data/mockData';
import { ChamferCard, SacredHexBadge, SectionHeader } from './SanctumDecor';

export interface ClusterTopologyDeckProps {
  readonly nodes: readonly ClusterNode[];
  readonly onProbe: () => void;
}

export const ClusterTopologyDeck: React.FC<ClusterTopologyDeckProps> = ({
  nodes,
  onProbe,
}) => {
  const epoch = nodes[0]?.epoch ?? 4092;

  return (
    <section aria-label="多节点集群拓扑与仲裁状态">
      <SectionHeader
        index="02"
        title="多节点拓扑与仲裁状态"
        enCode="CLUSTER TOPOLOGY"
        right={
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-mono text-[10.5px] font-semibold tracking-wider px-2.5 py-1 rounded-sm border border-primary/20 dark:border-outline/40 sanctum-glass text-ink-secondary dark:text-outline-soft whitespace-nowrap">
              EPOCH #{epoch} · QUORUM 3/3
            </span>
            <button
              type="button"
              onClick={onProbe}
              className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold px-2.5 py-1 rounded-sm border border-primary/20 dark:border-outline/40 sanctum-glass text-ink dark:text-surface-lowest hover:border-primary hover:text-primary transition-colors whitespace-nowrap"
            >
              <RefreshCw className="w-3 h-3" />
              <span>探测心跳</span>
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

      {/* Horizontal Topology Deck with Intertwined Curved Vector Rails & Laterano Hex Emblems */}
      <div className="relative">
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 120"
          preserveAspectRatio="none"
          fill="none"
          className="hidden lg:block pointer-events-none select-none absolute inset-x-4 top-1/2 -translate-y-1/2 h-24 w-[calc(100%-2rem)] text-primary/35 z-0"
        >
          <path
            d="M 20 60 C 200 10, 400 110, 600 60 S 1000 10, 1180 60"
            stroke="currentColor"
            strokeWidth="1.2"
          />
          <path
            d="M 20 60 C 200 110, 400 10, 600 60 S 1000 110, 1180 60"
            stroke="currentColor"
            strokeWidth="0.9"
            strokeDasharray="6 6"
            className="animate-curve-drift"
          />
          <line x1="20" y1="60" x2="1180" y2="60" stroke="currentColor" strokeOpacity="0.45" strokeDasharray="3 5" />
        </svg>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 relative z-10">
          {nodes.map((node) => {
            const isPrimary = node.role === 'PRIMARY';
            return (
              <ChamferCard
                key={node.id}
                chamfer
                crosshair={isPrimary}
                curveAccent
                className={`p-4 hover:border-primary/70 hover:-translate-y-0.5 transition-all ${
                  isPrimary ? 'border-primary/50 ring-1 ring-primary/20' : ''
                }`}
              >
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
                        {node.role}
                      </span>
                      <div className="text-[13.5px] font-bold text-ink dark:text-surface-lowest truncate mt-1">
                        {node.name}
                      </div>
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="font-mono text-sm font-bold text-primary dark:text-secondary-bright tabular-nums leading-none">
                      {node.latencyMs}ms
                    </div>
                    <span
                      className={`inline-flex items-center gap-1 font-mono text-[9px] font-bold mt-1.5 px-1.5 py-0.5 rounded-sm ${
                        node.status === 'online'
                          ? 'bg-emerald-soft text-emerald dark:bg-emerald/20'
                          : 'bg-primary-soft text-primary dark:bg-primary/20'
                      }`}
                    >
                      <span className="w-1 h-1 rounded-full bg-current" />
                      {node.status === 'online' ? 'SYNCED' : 'MIRROR'}
                    </span>
                  </div>
                </div>

                <div className="font-mono text-[10px] text-ink-muted truncate mb-2.5">
                  {node.transport} · {node.uptime}
                </div>

                <div className="space-y-2 pt-2 border-t border-primary/10 dark:border-outline/20">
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
              </ChamferCard>
            );
          })}
        </div>
      </div>
    </section>
  );
};
