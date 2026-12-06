import React from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ClusterTopologyDeck } from '../components/ClusterTopologyDeck';
import { ChamferCard, EditorialTag, PageBanner, RadialGauge } from '../components/SanctumDecor';

export interface MonitorPageProps {
  readonly store: ConsoleStore;
}

export const MonitorPage: React.FC<MonitorPageProps> = ({ store }) => {
  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="SEC-03"
        enTitle="Telemetry"
        variant="pulse"
        title="运行监控与多节点遥测"
        subtitle="实时追踪 OneBot 通道连接、消息吞吐、多节点心跳延迟、宿主机负载与控制层事件流。"
        right={
          <button
            type="button"
            onClick={store.runClusterProbe}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>刷新全网探针</span>
          </button>
        }
      />

      {/* Signature Klein-Blue Live Oscilloscope Banner (Differentiated Visual Anchor) */}
      <div className="relative overflow-hidden rounded-md klein-monolith text-on-primary p-5 sm:p-6 shadow-monolith flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="relative z-10 flex items-center gap-4">
          <div className="w-12 h-12 rounded-sm bg-on-primary/15 border border-on-primary/30 flex items-center justify-center shrink-0">
            <Activity className="w-6 h-6 text-on-primary" />
          </div>
          <div>
            <div className="font-mono text-[10px] tracking-[0.18em] text-on-primary/80">
              LIVE HEARTBEAT OSCILLOSCOPE // ONEBOT WS
            </div>
            <div className="text-xl font-bold mt-0.5">
              {!store.initialLoaded
                ? '正在同步实时遥测状态…'
                : `${store.overview.botOnline ? '主服务在线' : '部分链路待恢复'}${store.overview.latencyMs > 0 ? ` · 网关延迟 ${store.overview.latencyMs}ms` : ''} · ${store.overview.directChatOnline ? 'PWA 直连在线' : 'PWA 待机'}`}
            </div>
          </div>
        </div>
        <svg
          aria-hidden="true"
          viewBox="0 0 360 64"
          className="w-full lg:w-80 h-14 text-on-primary shrink-0"
          fill="none"
        >
          <path
            d="M0 36 H56 L72 14 L88 54 L104 28 L120 36 H188 L204 8 L222 58 L238 26 L252 36 H360"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M0 36 C 90 12, 180 60, 360 28"
            stroke="currentColor"
            strokeOpacity="0.35"
            strokeWidth="1"
            strokeDasharray="4 4"
          />
        </svg>
      </div>

      {/* 3 Precision Radial Arc Gauges */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {store.serverResources.bars.length === 0 ? (
          [0, 1, 2].map((i) => (
            <ChamferCard key={i} className="p-5 h-[132px] animate-pulse">
              <div className="h-3 w-20 bg-surface-high/60 rounded-sm mb-3" />
              <div className="h-8 w-28 bg-surface-high/50 rounded-sm" />
            </ChamferCard>
          ))
        ) : (
          store.serverResources.bars.map((bar, idx) => (
            <RadialGauge
              key={bar.label}
              label={bar.label}
              subLabel={`0${idx + 1} // HOST METRIC`}
              pct={bar.pct}
              tone={bar.tone}
            />
          ))
        )}
      </div>

      {/* Balanced 2-Col Link & Traffic */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-stretch">
        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <EditorialTag label="LINK // CHANNEL" accent="emerald" />
              <span className="font-mono text-[10px] text-ink-muted">WS v11</span>
            </div>
            <div className="divide-y divide-primary/10 dark:divide-outline/20 text-xs">
              {[
                ['主链路状态', `${store.overview.onebotOnline ? '在线' : '未连接'} · ${store.overview.backendName}`, store.overview.onebotOnline ? 'text-emerald' : 'text-amber'],
                ['最近心跳上报', `${store.overview.heartbeatNote}${store.overview.latencyMs > 0 ? ` (${store.overview.latencyMs} ms)` : ''}`, 'text-primary dark:text-secondary-bright'],
                ['活跃接入群组', `${store.overview.activeGroups} 个群组 · 直连待处理 ${store.overview.directChatPending}`, 'text-ink dark:text-surface-lowest'],
                ['共享内存 SHM', store.overview.shmText, 'text-ink dark:text-surface-lowest'],
              ].map(([k, v, cls]) => (
                <div key={k} className="flex justify-between py-2.5">
                  <span className="text-ink-muted">{k}</span>
                  <span className={`font-mono font-bold ${cls}`}>{v}</span>
                </div>
              ))}
            </div>
          </div>
        </ChamferCard>

        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <EditorialTag label="TRAFFIC // DAILY" accent="primary" />
              <span className="font-mono text-[10px] text-ink-muted">24H WINDOW</span>
            </div>
            <div className="divide-y divide-primary/10 dark:divide-outline/20 text-xs">
              {[
                ['今日总收发消息', `${store.overview.todayMessages} 条`],
                ['群聊消息 / 主动回复', `${store.overview.groupMsgCount} 条 / ${store.overview.replyCount} 次`],
                ['私聊消息 / 直连通道', `${store.overview.dmMsgCount} 条 · ${store.overview.directChatOnline ? '在线' : '待机'}`],
                ['超时与降级次数', `${store.overview.timeoutCount} 次`],
              ].map(([k, v]) => (
                <div key={k} className="flex justify-between py-2.5">
                  <span className="text-ink-muted">{k}</span>
                  <span className="font-mono font-bold text-ink dark:text-surface-lowest">{v}</span>
                </div>
              ))}
            </div>
          </div>
        </ChamferCard>
      </div>

      <ClusterTopologyDeck
        cluster={store.cluster}
        loading={!store.initialLoaded}
        onProbe={() => void store.runClusterProbe()}
      />

      <ChamferCard crosshair className="p-5">
        <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-3.5">
          控制层事件流 · RECENT EVENTS
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-primary/15 dark:border-outline/30 font-mono text-[10px] tracking-wider text-ink-muted uppercase">
                <th className="py-2 pr-4">时间</th>
                <th className="py-2 pr-4">模块</th>
                <th className="py-2 pr-4">事件详情</th>
                <th className="py-2 text-right">状态</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-primary/10 dark:divide-outline/20 text-xs">
              {store.operations.map((op) => (
                <tr key={op.id} className="hover:bg-primary-soft/30 dark:hover:bg-obsidian/60">
                  <td className="py-2.5 pr-4 font-mono text-ink-muted whitespace-nowrap">
                    {op.timestamp}
                  </td>
                  <td className="py-2.5 pr-4 font-bold text-ink dark:text-surface-lowest whitespace-nowrap">
                    {op.module}
                  </td>
                  <td className="py-2.5 pr-4 text-ink-secondary dark:text-outline-soft">
                    {op.event}
                  </td>
                  <td className="py-2.5 text-right font-mono font-bold text-primary dark:text-secondary-bright">
                    {op.status}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </ChamferCard>
    </div>
  );
};
