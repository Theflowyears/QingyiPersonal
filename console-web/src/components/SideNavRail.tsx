import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  Activity,
  Archive,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Feather,
  History,
  LayoutGrid,
  MessageCircle,
  Radio,
  SlidersHorizontal,
  Smile,
  UserRound,
  Users,
  X,
  Zap,
} from 'lucide-react';
import { getBootConfig } from '../api/client';
import { type ClusterSummary } from '../hooks/useConsoleStore';
import { NAV_ITEMS, type NavItemDef } from '../data/mockData';

export interface SideNavRailProps {
  readonly collapsed: boolean;
  readonly onToggleCollapse: () => void;
  readonly mobileOpen: boolean;
  readonly onCloseMobile: () => void;
  readonly cluster: ClusterSummary;
  readonly loading?: boolean;
}

const ICON_MAP: Record<string, React.ComponentType<{ className?: string }>> = {
  LayoutGrid,
  Radio,
  Activity,
  UserRound,
  Archive,
  Smile,
  Cpu,
  Feather,
  SlidersHorizontal,
  Users,
  Zap,
};

const GROUPS: readonly { readonly title: NavItemDef['group']; readonly idx: string }[] = [
  { title: '01 // 运行', idx: '01' },
  { title: '02 // 对话', idx: '02' },
  { title: '03 // 配置', idx: '03' },
  { title: '04 // 分析', idx: '04' },
];

export const SideNavRail: React.FC<SideNavRailProps> = ({
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  cluster,
  loading = false,
}) => {
  const { pathname } = useLocation();
  const boot = getBootConfig();
  const ownerLabel =
    cluster.owner === 'hk'
      ? 'HK 主节点在线'
      : cluster.owner === 'us'
      ? 'US 热备接管'
      : cluster.available
      ? '单机主节点'
      : loading
      ? '心跳同步中…'
      : '等待集群状态';
  const syncText =
    cluster.syncAgeSec != null
      ? cluster.syncAgeSec < 60
        ? '刚刚同步'
        : `${Math.round(cluster.syncAgeSec / 60)}m 前同步`
      : '本地运行';

  const renderNavList = (isDrawer: boolean) => {
    const mini = !isDrawer && collapsed;
    return (
      <div className="flex flex-col h-full">
        {isDrawer ? (
          <div className="flex items-center justify-between px-4 py-3.5 border-b border-outline-soft dark:border-outline/30">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 bg-primary rotate-45" />
              <span className="font-mono text-xs font-bold tracking-[0.16em] text-ink dark:text-surface-lowest">
                SANCTUM // NAV
              </span>
            </div>
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="关闭导航抽屉"
              className="p-1.5 rounded-md text-ink-secondary hover:text-primary"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        ) : null}

        <div className="flex-1 overflow-y-auto px-3 py-4 space-y-5">
          {GROUPS.map((g) => {
            const items = NAV_ITEMS.filter((item) => item.group === g.title);
            return (
              <div key={g.title}>
                {!mini ? (
                  <div className="flex items-center justify-between px-2.5 mb-2">
                    <span className="font-mono text-[10px] font-semibold tracking-[0.14em] text-ink-muted uppercase whitespace-nowrap">
                      {g.title}
                    </span>
                    <span className="font-serif italic text-base leading-none text-outline-soft dark:text-outline/50 select-none">
                      {g.idx}
                    </span>
                  </div>
                ) : (
                  <div className="h-px bg-outline-soft dark:bg-outline/30 my-2 mx-1" />
                )}

                <div className="space-y-1">
                  {items.map((item) => {
                    const active = pathname === item.path;
                    const IconComp = ICON_MAP[item.icon] || LayoutGrid;
                    return (
                      <Link
                        key={item.id}
                        to={item.path}
                        onClick={isDrawer ? onCloseMobile : undefined}
                        title={mini ? item.label : undefined}
                        className={`relative flex items-center ${
                          mini ? 'justify-center px-0' : 'justify-between px-3'
                        } h-10 rounded-md text-[13px] font-semibold transition-all whitespace-nowrap ${
                          active
                            ? 'bg-primary-soft dark:bg-primary/20 text-primary dark:text-secondary-bright'
                            : 'text-ink-secondary dark:text-outline-soft hover:bg-surface-low dark:hover:bg-obsidian-soft hover:text-ink dark:hover:text-surface-lowest'
                        }`}
                      >
                        {active ? (
                          <span
                            aria-hidden="true"
                            className="absolute left-0 top-1.5 bottom-1.5 w-[3px] bg-primary dark:bg-secondary-bright rounded-r-sm"
                          />
                        ) : null}
                        <span className="flex items-center gap-2.5 min-w-0">
                          <IconComp className="w-4 h-4 shrink-0" />
                          {!mini ? <span className="truncate">{item.label}</span> : null}
                        </span>
                        {!mini && active ? (
                          <span className="w-1.5 h-1.5 bg-primary dark:bg-secondary-bright shrink-0" />
                        ) : null}
                      </Link>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>

        {/* Bottom PWA Direct Chat Launcher + Obsidian Heartbeat Monolith + Classic Backup */}
        <div className="p-3 border-t border-outline-soft dark:border-outline/30 space-y-2">
          {boot.production ? (
            <a
              href={boot.chatUrl}
              title="打开独立 PWA 直连私聊窗口"
              className={`w-full flex items-center ${
                mini ? 'justify-center px-0' : 'justify-between px-3'
              } h-10 rounded-md klein-monolith text-on-primary text-xs font-bold shadow-sm hover:brightness-105 transition-all whitespace-nowrap`}
            >
              <span className="flex items-center gap-2 min-w-0">
                <MessageCircle className="w-4 h-4 shrink-0" />
                {!mini ? <span className="truncate">PWA 直连私聊</span> : null}
              </span>
              {!mini ? <ArrowUpRight className="w-3.5 h-3.5 shrink-0 opacity-90" /> : null}
            </a>
          ) : (
            <Link
              to="/chat"
              onClick={isDrawer ? onCloseMobile : undefined}
              title="打开独立 PWA 直连私聊窗口"
              className={`w-full flex items-center ${
                mini ? 'justify-center px-0' : 'justify-between px-3'
              } h-10 rounded-md klein-monolith text-on-primary text-xs font-bold shadow-sm hover:brightness-105 transition-all whitespace-nowrap`}
            >
              <span className="flex items-center gap-2 min-w-0">
                <MessageCircle className="w-4 h-4 shrink-0" />
                {!mini ? <span className="truncate">PWA 直连私聊</span> : null}
              </span>
              {!mini ? <ArrowUpRight className="w-3.5 h-3.5 shrink-0 opacity-90" /> : null}
            </Link>
          )}

          {!mini ? (
            <Link
              to="/monitor"
              onClick={isDrawer ? onCloseMobile : undefined}
              title="点击查看三节点实时监控与仲裁详情"
              className="group block rounded-md p-3.5 border border-primary/25 dark:border-primary/35 bg-gradient-to-br from-[#e7f1ff] via-[#f4f8ff] to-[#ffffff] dark:from-[#132544] dark:via-[#10203a] dark:to-[#0d1930] text-ink dark:text-surface-lowest hover:border-primary hover:shadow-sanctum-lg hover:-translate-y-0.5 transition-all relative overflow-hidden"
            >
              <div className="flex items-center justify-between gap-2 mb-2">
                <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-bold tracking-[0.12em] text-primary dark:text-secondary-bright">
                  <Radio className="w-3 h-3" />
                  LINK HEARTBEAT
                </span>
                <span className="inline-flex items-center gap-1 font-mono text-[9.5px] font-semibold text-primary/80 dark:text-secondary-bright group-hover:translate-x-0.5 transition-transform">
                  <span>监控</span>
                  <ArrowUpRight className="w-3 h-3" />
                </span>
              </div>
              <div className="flex items-end justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`w-2 h-2 rounded-full shrink-0 ${
                        cluster.onlineCount > 0 ? 'bg-emerald' : 'bg-amber'
                      }`}
                    />
                    <span className="font-mono text-xs font-bold tracking-wide truncate">
                      {ownerLabel}
                    </span>
                  </div>
                  <div className="font-mono text-[10px] text-ink-secondary dark:text-outline-soft mt-1 truncate">
                    {cluster.available
                      ? `节点 ${cluster.onlineCount}/${cluster.totalCount} · EPOCH #${cluster.epoch}`
                      : '实时状态加载中…'}
                  </div>
                  <div className="font-mono text-[9.5px] text-primary/85 dark:text-secondary-bright/85 mt-0.5 truncate">
                    {cluster.available
                      ? `DB ${cluster.syncDbCount} 库 · ${syncText}${cluster.hkProbeStatus ? ` · HTTP ${cluster.hkProbeStatus}` : ''}`
                      : '点击进入运行监控'}
                  </div>
                </div>
                <div className="flex items-end gap-[3px] h-6 shrink-0" aria-hidden="true">
                  {[0.4, 0.9, 0.6, 1, 0.75, 0.5].map((h, i) => (
                    <span
                      key={i}
                      style={{ animationDelay: `${i * 0.16}s`, height: `${Math.round(h * 100)}%` }}
                      className="w-[3px] bg-primary/80 dark:bg-secondary-bright rounded-sm animate-wave-bar"
                    />
                  ))}
                </div>
              </div>
            </Link>
          ) : (
            <Link
              to="/monitor"
              title={`${ownerLabel} · 点击查看监控`}
              className="w-full h-9 flex items-center justify-center rounded-md border border-primary/25 bg-primary-soft/60 text-primary hover:bg-primary hover:text-on-primary transition-colors"
            >
              <Radio className="w-4 h-4" />
            </Link>
          )}

          {!mini && boot.production ? (
            <a
              href={boot.classicUrl}
              className="w-full h-7 flex items-center justify-center gap-1.5 rounded-md text-ink-muted hover:text-primary font-mono text-[10px] tracking-[0.08em] transition-colors"
            >
              <History className="w-3 h-3" />
              <span>切换旧版备份控制台</span>
            </a>
          ) : null}

          {!isDrawer ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              className="w-full h-8 flex items-center justify-center gap-2 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian-soft text-ink-secondary dark:text-outline-soft hover:border-primary hover:text-primary font-mono text-[10px] tracking-[0.14em] uppercase transition-colors"
            >
              {collapsed ? (
                <ChevronRight className="w-3.5 h-3.5" />
              ) : (
                <>
                  <span>COLLAPSE RAIL</span>
                  <ChevronLeft className="w-3.5 h-3.5" />
                </>
              )}
            </button>
          ) : null}
        </div>
      </div>
    );
  };

  return (
    <>
      {/* Desktop Sticky Rail */}
      <aside
        className={`hidden lg:block sticky top-16 h-[calc(100vh-4rem)] shrink-0 bg-surface-lowest/76 dark:bg-obsidian/84 backdrop-blur-xl border-r border-primary/15 dark:border-outline/30 transition-[width] duration-200 ${
          collapsed ? 'w-[72px]' : 'w-[240px]'
        }`}
      >
        {renderNavList(false)}
      </aside>

      {/* Mobile Slide-Over Drawer */}
      {mobileOpen ? (
        <div className="lg:hidden fixed inset-0 z-50 flex">
          <div
            onClick={onCloseMobile}
            className="fixed inset-0 bg-obsidian/45 backdrop-blur-xs"
            aria-hidden="true"
          />
          <aside className="relative z-10 w-[276px] max-w-[84vw] h-full bg-surface-lowest dark:bg-obsidian shadow-2xl border-r border-outline-soft dark:border-outline/30">
            {renderNavList(true)}
          </aside>
        </div>
      ) : null}
    </>
  );
};
