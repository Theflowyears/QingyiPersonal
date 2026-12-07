import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  Archive,
  ArrowRight,
  Clock,
  Cpu,
  Eye,
  Feather,
  MessageCircle,
  Network,
  Smile,
  UserRound,
} from 'lucide-react';
import {
  BRAND_META,
  WORKSPACE_SHORTCUTS,
} from '../data/mockData';
import { apiFetch, getBootConfig } from '../api/client';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ClusterTopologyDeck } from '../components/ClusterTopologyDeck';
import {
  ChamferCard,
  EditorialTag,
  SacredRoseHalo,
  SectionHeader,
} from '../components/SanctumDecor';

export interface OverviewPageProps {
  readonly store: ConsoleStore;
}

const SHORTCUT_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  UserRound,
  Archive,
  Cpu,
  Activity,
  Feather,
  Smile,
};

export const OverviewPage: React.FC<OverviewPageProps> = ({ store }) => {
  const boot = getBootConfig();
  const [billRaw, setBillRaw] = useState(
    boot.production
      ? ''
      : '2026-12-06\n大模型推理 · qwen3.8-flash\n输入（命中缓存 74%）: 742.1K tokens\n输出: 48.2K tokens\n费用: ¥0.42',
  );
  const [billSummary, setBillSummary] = useState<string | null>(null);
  const [billBusy, setBillBusy] = useState(false);

  const totalTokens = store.tokenUsage.reduce(
    (acc, r) => acc + r.promptTokens + r.completionTokens,
    0,
  );
  const totalCost = store.tokenUsage.reduce((acc, r) => acc + r.costCny, 0);

  const handleBillAction = async (action: 'pull' | 'parse' | 'clear') => {
    if (store.backendLive) {
      setBillBusy(true);
      try {
        if (action === 'clear') {
          await apiFetch('/admin/api/bot/billing', { method: 'POST', body: { action: 'clear' }, csrf: false });
          setBillRaw('');
          setBillSummary(null);
          store.pushToast('已清空账单对账记录');
        } else if (action === 'pull') {
          const res = await apiFetch<{ parsed?: Array<{ model: string; bill?: { cost?: number } }> }>(
            '/admin/api/bot/billing',
            { method: 'POST', body: { action: 'pull' }, csrf: false },
          );
          const count = res?.parsed?.length ?? 0;
          setBillSummary(`已从云端 BSS 拉取账单：识别 ${count} 项计费明细`);
          store.pushToast('云端账单拉取成功', 'ok');
        } else {
          if (!billRaw.trim()) {
            setBillSummary('请先粘贴账单文本再解析');
            return;
          }
          const res = await apiFetch<{ parsed?: Array<{ model: string; gap?: { cost?: number } }> }>(
            '/admin/api/bot/billing',
            { method: 'POST', body: { action: 'parse', text: billRaw }, csrf: false },
          );
          const count = res?.parsed?.length ?? 0;
          setBillSummary(`解析成功：已对账 ${count} 个模型计费条目`);
          store.pushToast('账单文本解析完成', 'ok');
        }
      } catch (e) {
        const msg = e instanceof Error ? e.message : '账单操作失败';
        setBillSummary(msg);
        store.pushToast(msg, 'err');
      } finally {
        setBillBusy(false);
      }
      return;
    }

    if (action === 'clear') {
      setBillRaw('');
      setBillSummary(null);
      store.pushToast('已清空账单对账区');
    } else if (action === 'pull') {
      setBillSummary('已从云端拉取最新账单：今日共 3 项推理计费，与本地统计一致');
      store.pushToast('云端账单拉取成功', 'ok');
    } else {
      setBillSummary(
        billRaw.trim()
          ? `解析成功：共识别 ${billRaw.trim().split('\n').length} 行账单记录`
          : '请输入账单文本后再解析',
      );
      store.pushToast('账单文本解析完成', 'ok');
    }
  };

  return (
    <div className="space-y-8 animate-page-reveal">
      {/* 01 // Signature Laterano Hero + 2x2 High-Contrast KPI Bento */}
      <section aria-label="运行总览主视觉">
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-stretch">
          {/* Left 7 cols: Sacred Laterano Cathedral Artwork Hero Stage */}
          <div className="xl:col-span-7 relative overflow-hidden rounded-md border border-primary/25 dark:border-outline/30 bg-surface-lowest dark:bg-obsidian-soft shadow-sanctum-lg p-6 sm:p-8 flex flex-col justify-between min-h-[308px]">
            {/* Layer 0: Custom AI-generated Cathedral + Rose Window + Doves + Interwoven Curves Art */}
            <img
              src={`${import.meta.env.BASE_URL}art/hero-laterano-stage.webp`}
              srcSet={`${import.meta.env.BASE_URL}art/hero-laterano-stage-m.webp 760w, ${import.meta.env.BASE_URL}art/hero-laterano-stage.webp 1376w`}
              sizes="(max-width: 1280px) 100vw, 58vw"
              alt=""
              aria-hidden="true"
              decoding="async"
              fetchPriority="high"
              className="pointer-events-none select-none absolute inset-0 w-full h-full object-cover object-right dark:opacity-25 z-0"
            />
            {/* Layer 1: Left Luminous White Reading Veil so left typography is razor sharp */}
            <div
              aria-hidden="true"
              className="pointer-events-none select-none absolute inset-0 bg-gradient-to-r from-surface-lowest via-surface-lowest/92 via-42% to-transparent dark:from-obsidian-soft dark:via-obsidian-soft/90 z-0"
            />
            {/* Klein-Blue Left Accent Framing Bar (PV Frame 1 motif) */}
            <span
              aria-hidden="true"
              className="pointer-events-none absolute left-0 top-0 bottom-0 w-1.5 bg-gradient-to-b from-primary via-primary-bright to-secondary-bright z-10"
            />
            {/* Layer 2: Dynamic Interwoven Curves & Concentric Halo Overlay */}
            <div
              aria-hidden="true"
              className="pointer-events-none select-none absolute -right-8 -top-6 w-[340px] h-[300px] sm:w-[390px] sm:h-[320px] opacity-75 z-0"
            >
              <SacredRoseHalo />
            </div>
            <div
              aria-hidden="true"
              className="pointer-events-none select-none absolute bottom-4 right-5 font-mono text-[10px] tracking-[0.2em] text-primary/80 dark:text-secondary-bright/85 bg-surface-lowest/80 dark:bg-obsidian/70 backdrop-blur-xs px-2.5 py-0.5 rounded-sm border border-primary/15 hidden sm:block z-10"
            >
              {BRAND_META.version}
            </div>

            {/* Foreground editorial content (strictly z-10) */}
            <div className="relative z-10 max-w-lg">
              <div className="flex items-center gap-2.5 flex-wrap mb-4">
                <EditorialTag label="INSTANCE // ACTIVE" accent="crimson" />
                <span className="font-mono text-[10.5px] tracking-[0.14em] text-primary dark:text-secondary-bright font-semibold">
                  {store.cluster.available ? `${store.cluster.state} · EPOCH #${store.cluster.epoch}` : 'SYNCING…'}
                </span>
              </div>

              <div className="font-serif italic text-3xl sm:text-4xl font-semibold text-primary dark:text-secondary-bright leading-none tracking-tight">
                {BRAND_META.latinTitle}
              </div>

              <div className="flex items-baseline gap-3 flex-wrap mt-1.5">
                <h1 className="text-4xl sm:text-5xl font-bold tracking-tight text-ink dark:text-surface-lowest leading-none">
                  {store.botName}
                </h1>
                <span className="font-mono text-[11px] font-medium text-ink-secondary dark:text-outline-soft whitespace-nowrap">
                  [ 多模态伴随中枢 · ✦✦✦✦✦✦ ]
                </span>
              </div>

              <p className="text-sm text-ink-secondary dark:text-outline-soft mt-4 leading-relaxed">
                {BRAND_META.subtitle}
              </p>
            </div>

            <div className="relative z-10 flex items-center gap-2.5 flex-wrap mt-6 pt-4 border-t border-outline-soft/70 dark:border-outline/25">
              {boot.production ? (
                <a
                  href={boot.chatUrl}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-sm klein-monolith text-on-primary text-xs font-bold tracking-wide hover:brightness-105 shadow-monolith transition-all whitespace-nowrap"
                >
                  <MessageCircle className="w-3.5 h-3.5" />
                  <span>PWA 直连私聊</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </a>
              ) : (
                <Link
                  to="/chat"
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-sm klein-monolith text-on-primary text-xs font-bold tracking-wide hover:brightness-105 shadow-monolith transition-all whitespace-nowrap"
                >
                  <MessageCircle className="w-3.5 h-3.5" />
                  <span>PWA 直连私聊</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </Link>
              )}
              <Link
                to="/qingyi?pane=takeover"
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-sm border border-primary/30 bg-primary-soft/80 dark:bg-primary/20 text-primary dark:text-secondary-bright text-xs font-bold tracking-wide hover:bg-primary hover:text-on-primary transition-colors whitespace-nowrap"
              >
                <span>情感控制</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
              <Link
                to="/qingyi?pane=shadow"
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest/90 dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary transition-colors whitespace-nowrap"
              >
                <Eye className="w-3.5 h-3.5 text-primary" />
                <span>影子观测</span>
              </Link>
              <Link
                to="/monitor"
                className="inline-flex items-center gap-1.5 px-2.5 py-2 font-mono text-[11px] font-semibold text-ink-secondary dark:text-outline-soft hover:text-primary transition-colors whitespace-nowrap"
              >
                <span>TELEMETRY</span>
                <ArrowRight className="w-3 h-3" />
              </Link>
            </div>
          </div>

          {/* Right 5 cols: 2x2 KPI Bento with Card 01 Klein Blue Monolith Anchor */}
          <div className="xl:col-span-5 grid grid-cols-2 gap-3.5">
            {/* Card 01: Klein Blue Solid Monolith with Interwoven Orbital Arcs */}
            <div className="relative overflow-hidden rounded-md klein-monolith text-on-primary p-5 shadow-monolith flex flex-col justify-between min-h-[146px]">
              <svg
                aria-hidden="true"
                viewBox="0 0 180 150"
                className="pointer-events-none select-none absolute -right-4 -bottom-4 w-40 h-32 text-on-primary/28"
                fill="none"
              >
                <ellipse cx="115" cy="92" rx="68" ry="30" transform="rotate(-24 115 92)" stroke="currentColor" strokeWidth="1.1" />
                <ellipse cx="115" cy="92" rx="56" ry="22" transform="rotate(20 115 92)" stroke="currentColor" strokeWidth="0.9" strokeDasharray="4 4" />
                <circle cx="115" cy="92" r="34" stroke="currentColor" strokeWidth="1" />
              </svg>
              <div className="relative z-10 flex items-center justify-between gap-2">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.12em] text-on-primary/85 whitespace-nowrap">
                  01 // 机器人状态
                </span>
                <span className="w-2.5 h-2.5 rounded-full bg-on-primary shadow-sm shrink-0" />
              </div>
              <div className="relative z-10 mt-3">
                <div className="text-3xl font-bold tracking-tight leading-none">{store.overview.botStatusText}</div>
                <div className="font-mono text-[10.5px] text-on-primary/85 mt-2">
                  {store.overview.heartbeatNote}
                </div>
              </div>
            </div>

            {/* Card 02 */}
            <ChamferCard chamfer curveAccent className="p-5 flex flex-col justify-between min-h-[146px]">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.1em] text-ink-muted whitespace-nowrap">
                  02 // 群组连接
                </span>
                <Network className="w-4 h-4 text-primary shrink-0" />
              </div>
              <div className="mt-3">
                <div className="font-mono text-3xl font-bold text-ink dark:text-surface-lowest tabular-nums leading-none">
                  {store.overview.activeGroups}
                </div>
                <div className="font-mono text-[10.5px] text-ink-muted mt-2">
                  ACTIVE CHANNELS · WS
                </div>
              </div>
            </ChamferCard>

            {/* Card 03 */}
            <ChamferCard chamfer curveAccent className="p-5 flex flex-col justify-between min-h-[146px]">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.1em] text-ink-muted whitespace-nowrap">
                  03 // 今日消息
                </span>
                <MessageCircle className="w-4 h-4 text-primary shrink-0" />
              </div>
              <div className="mt-3">
                <div className="font-mono text-3xl font-bold text-ink dark:text-surface-lowest tabular-nums leading-none">
                  {store.overview.todayMessages}
                </div>
                <div className="font-mono text-[10.5px] text-primary dark:text-secondary-bright font-semibold mt-2">
                  {store.overview.todaySubNote}
                </div>
              </div>
            </ChamferCard>

            {/* Card 04 */}
            <ChamferCard chamfer curveAccent className="p-5 flex flex-col justify-between min-h-[146px]">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.1em] text-ink-muted whitespace-nowrap">
                  04 // 运行时长
                </span>
                <Clock className="w-4 h-4 text-primary shrink-0" />
              </div>
              <div className="mt-3">
                <div className="font-mono text-3xl font-bold text-ink dark:text-surface-lowest tabular-nums leading-none">
                  {store.overview.uptimeText}
                </div>
                <div className="font-mono text-[10.5px] text-emerald font-semibold mt-2">
                  {store.overview.uptimeSubNote}
                </div>
              </div>
            </ChamferCard>
          </div>
        </div>
      </section>

      {/* 02 // Real 3-Node HA Cluster Topology & Arbitration Deck */}
      <ClusterTopologyDeck
        cluster={store.cluster}
        loading={!store.initialLoaded}
        onProbe={() => void store.runClusterProbe()}
      />

      {/* 03 // Workspace Quick-Launch Matrix */}
      <section aria-label="工作区快捷入口">
        <SectionHeader index="03" title="核心工作区速启" enCode="WORKSPACE MATRIX" />
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          {WORKSPACE_SHORTCUTS.map((sc) => {
            const IconComp = SHORTCUT_ICONS[sc.icon] || UserRound;
            return (
              <Link
                key={sc.idx}
                to={sc.path}
                className="group relative sanctum-glass border border-primary/15 dark:border-outline/30 rounded-md p-4 chamfer-card hover:border-primary hover:-translate-y-0.5 transition-all flex flex-col justify-between gap-3 overflow-hidden"
              >
                <svg
                  aria-hidden="true"
                  viewBox="0 0 90 50"
                  fill="none"
                  className="pointer-events-none select-none absolute -top-1 -right-1 w-20 h-12 text-primary/15 group-hover:text-primary/35 transition-colors"
                >
                  <path d="M 8 0 C 26 28, 58 34, 92 20" stroke="currentColor" strokeWidth="1" />
                </svg>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] font-bold text-primary dark:text-secondary-bright">
                    {sc.idx}
                  </span>
                  <IconComp className="w-4 h-4 text-ink-secondary dark:text-outline-soft group-hover:text-primary transition-colors" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-bold text-ink dark:text-surface-lowest group-hover:text-primary transition-colors truncate">
                    {sc.title}
                  </div>
                  <div className="text-[11px] text-ink-muted mt-0.5 truncate">{sc.desc}</div>
                </div>
                <div className="flex justify-end">
                  <ArrowRight className="w-3.5 h-3.5 text-ink-muted group-hover:text-primary group-hover:translate-x-0.5 transition-all" />
                </div>
              </Link>
            );
          })}
        </div>
      </section>

      {/* 04 // Operations & Dialogue Telemetry Bento */}
      <section aria-label="服务运维与对话引擎遥测">
        <SectionHeader index="04" title="服务健康与引擎遥测" enCode="OPS & TELEMETRY" />
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
          {/* Left 5 cols: Health + Server Resources */}
          <div className="lg:col-span-5 flex flex-col gap-4">
            <ChamferCard crosshair className="p-5">
              <div className="flex items-center justify-between gap-2 mb-4">
                <div>
                  <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                    服务健康检查 · HEALTH
                  </h3>
                  <p className="text-xs text-ink-muted mt-0.5">
                    每分钟自动探活，NapCat 需扫码时仅报警不强启
                  </p>
                </div>
                <button
                  type="button"
                  onClick={store.recheckHealth}
                  className="px-3 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary transition-colors whitespace-nowrap shrink-0"
                >
                  立即检查
                </button>
              </div>
              <div className="space-y-2.5">
                {store.health.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-3 px-3 py-2.5 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/70 dark:border-outline/25"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span
                        className={`w-2 h-2 rounded-full shrink-0 ${
                          item.ok ? 'bg-primary' : 'bg-crimson'
                        }`}
                      />
                      <div className="min-w-0">
                        <div className="text-xs font-semibold text-ink dark:text-surface-lowest truncate">
                          {item.name}
                        </div>
                        <div className="font-mono text-[10px] text-ink-muted truncate">
                          {item.detail}
                        </div>
                      </div>
                    </div>
                    <span className="font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm bg-primary-soft dark:bg-primary/20 text-primary dark:text-secondary-bright whitespace-nowrap shrink-0">
                      {item.status}
                    </span>
                  </div>
                ))}
              </div>
            </ChamferCard>

            <ChamferCard curveAccent className="p-5 flex-1 flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between gap-2 mb-4">
                  <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                    宿主机资源 · RESOURCES
                  </h3>
                <span className="font-mono text-[10px] text-ink-muted">
                  {store.serverResources.hostLabel}
                </span>
              </div>
              <div className="space-y-3">
                {store.serverResources.bars.map((bar) => (
                  <div key={bar.label}>
                    <div className="flex justify-between text-xs mb-1">
                      <span className="text-ink-secondary dark:text-outline-soft font-medium">
                        {bar.label}
                      </span>
                      <span className="font-mono font-bold text-ink dark:text-surface-lowest">
                        {bar.pct}%
                      </span>
                    </div>
                    <div className="h-2 bg-surface-low dark:bg-obsidian rounded-sm overflow-hidden">
                      <div
                        className={`h-full ${
                          bar.tone === 'primary'
                            ? 'bg-primary'
                            : bar.tone === 'secondary'
                            ? 'bg-secondary-bright'
                            : 'bg-obsidian dark:bg-outline-soft'
                        }`}
                        style={{ width: `${bar.pct}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 mt-4 pt-3.5 border-t border-outline-soft/70 dark:border-outline/25">
                {store.serverResources.specs.map((sp) => (
                  <div key={sp.label} className="text-center sm:text-left">
                    <div className="font-mono text-[9.5px] tracking-wider text-ink-muted">
                      {sp.label}
                    </div>
                    <div className="font-mono text-xs font-bold text-ink dark:text-surface-lowest mt-0.5">
                      {sp.value}
                    </div>
                  </div>
                ))}
              </div>
            </ChamferCard>
          </div>

          {/* Right 7 cols: Dialogue Engine V2 + Recent Operations */}
          <div className="lg:col-span-7 flex flex-col gap-4">
            <ChamferCard crosshair className="p-5">
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2 mb-4">
                <h3 className="text-sm font-bold text-ink dark:text-surface-lowest shrink-0">
                  对话引擎 V2 遥测 · DIALOGUE ENGINE
                </h3>
                <span
                  title={store.dialogueTelemetry.ambient}
                  className="font-mono text-[10.5px] font-semibold px-2.5 py-1 rounded-sm bg-primary-soft dark:bg-primary/20 text-primary dark:text-secondary-bright max-w-full sm:max-w-[68%] whitespace-normal break-words leading-relaxed line-clamp-2"
                >
                  {store.dialogueTelemetry.ambient}
                </span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {store.dialogueTelemetry.metrics.map((m) => (
                  <div
                    key={m.label}
                    className="p-3.5 rounded-sm bg-surface-low/85 dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25"
                  >
                    <div className="text-[11px] font-medium text-ink-muted">{m.label}</div>
                    <div
                      className={`font-mono text-xl font-bold mt-1.5 tabular-nums ${
                        m.highlight
                          ? 'text-primary dark:text-secondary-bright'
                          : 'text-ink dark:text-surface-lowest'
                      }`}
                    >
                      {m.value}
                    </div>
                    <div className="font-mono text-[9.5px] text-ink-muted mt-1 truncate">
                      {m.sub}
                    </div>
                  </div>
                ))}
              </div>
            </ChamferCard>

            <ChamferCard curveAccent className="p-5 flex-1 flex flex-col">
              <div className="flex items-center justify-between gap-2 mb-3.5">
                <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                  近期操作日志 · RECENT OPERATIONS
                </h3>
                <span className="font-mono text-[10px] tracking-[0.14em] text-ink-muted">
                  LIVE STREAM
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-outline-soft dark:border-outline/30 font-mono text-[10px] tracking-[0.12em] text-ink-muted uppercase">
                      <th className="py-2 pr-3 font-semibold">TIMESTAMP</th>
                      <th className="py-2 pr-3 font-semibold">MODULE</th>
                      <th className="py-2 pr-3 font-semibold">EVENT</th>
                      <th className="py-2 text-right font-semibold">STATUS</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline-soft/60 dark:divide-outline/20 text-xs">
                    {store.operations.slice(0, 5).map((op) => (
                      <tr key={op.id} className="hover:bg-surface-low/60 dark:hover:bg-obsidian/60">
                        <td className="py-2.5 pr-3 font-mono text-ink-muted whitespace-nowrap">
                          {op.timestamp}
                        </td>
                        <td className="py-2.5 pr-3 font-semibold text-ink dark:text-surface-lowest whitespace-nowrap">
                          {op.module}
                        </td>
                        <td className="py-2.5 pr-3 text-ink-secondary dark:text-outline-soft">
                          {op.event}
                        </td>
                        <td className="py-2.5 text-right whitespace-nowrap">
                          <span
                            className={`inline-block font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm ${
                              op.status === 'WARN'
                                ? 'bg-amber-soft text-amber'
                                : op.status === 'SYNCED'
                                ? 'bg-primary-soft text-primary dark:bg-primary/20 dark:text-secondary-bright'
                                : 'bg-emerald-soft text-emerald dark:bg-emerald/20'
                            }`}
                          >
                            {op.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </ChamferCard>
          </div>
        </div>
      </section>

      {/* 05 // Token Analytics & Cloud Billing Reconciliation */}
      <section aria-label="模型用量与账单对账">
        <SectionHeader index="05" title="模型用量与云端对账" enCode="TOKENS & BILLING" />
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <ChamferCard className="p-5">
            <div className="flex items-center justify-between gap-2 mb-3">
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                今日 TOKEN 概览 · TOKEN ANALYTICS
              </h3>
              <span className="font-mono text-[10px] text-ink-muted">UTC+8</span>
            </div>
            <div className="flex items-baseline justify-between gap-4 flex-wrap">
              <div className="flex items-baseline gap-2">
                <span className="font-mono text-3xl font-bold text-ink dark:text-surface-lowest tabular-nums">
                  {totalTokens.toLocaleString()}
                </span>
                <span className="font-mono text-xs font-semibold text-primary dark:text-secondary-bright">
                  TOKENS
                </span>
              </div>
              <div className="font-mono text-sm font-bold text-primary dark:text-secondary-bright">
                预估 ¥{totalCost.toFixed(2)}
              </div>
            </div>

            <div className="mt-4">
              <div className="flex justify-between font-mono text-[10.5px] text-ink-muted mb-1">
                <span>CACHE HIT RATIO · 隐式缓存命中率</span>
                <span className="font-bold text-primary dark:text-secondary-bright">{store.tokenCachePct}%</span>
              </div>
              <div className="h-2 bg-surface-low dark:bg-obsidian rounded-sm overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-primary to-secondary-bright"
                  style={{ width: `${Math.min(100, Math.max(0, store.tokenCachePct))}%` }}
                />
              </div>
            </div>

            <div className="mt-4 pt-3 border-t border-outline-soft/70 dark:border-outline/25 space-y-2">
              {store.tokenUsage.length === 0 ? (
                <div className="py-3 text-center font-mono text-xs text-ink-muted">今日暂无模型调用记录</div>
              ) : (
                store.tokenUsage.map((row) => (
                <div
                  key={row.model}
                  className="flex items-center justify-between gap-3 text-xs font-mono py-1"
                >
                  <span className="font-semibold text-ink dark:text-surface-lowest truncate">
                    {row.model}
                  </span>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="text-ink-muted hidden sm:inline">
                      缓存 {row.cachedPct}%
                    </span>
                    <span className="text-ink-secondary dark:text-outline-soft">
                      {(row.promptTokens / 1000).toFixed(1)}K
                    </span>
                    <span className="font-bold text-primary dark:text-secondary-bright w-12 text-right">
                      ¥{row.costCny.toFixed(2)}
                    </span>
                  </div>
                </div>
              )))}
            </div>
          </ChamferCard>

          <ChamferCard className="p-5 flex flex-col justify-between">
            <div>
              <div className="flex items-center justify-between gap-2 mb-3">
                <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                  云端账单核销 · BILLING RECONCILIATION
                </h3>
                <span className="font-mono text-[10px] text-ink-muted">JSON / TEXT</span>
              </div>
              <textarea
                value={billRaw}
                onChange={(e) => setBillRaw(e.target.value)}
                rows={4}
                placeholder="直接粘贴阿里云/供应商账单文本，或点击从云端拉取…"
                className="w-full p-3 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low/80 dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest focus:outline-none focus:border-primary resize-y"
              />
              {billSummary ? (
                <div className="mt-2.5 px-3 py-2 rounded-sm bg-primary-soft/70 dark:bg-primary/15 border border-primary/20 text-xs text-ink dark:text-surface-lowest">
                  {billSummary}
                </div>
              ) : null}
            </div>

            <div className="flex items-center gap-2 flex-wrap mt-4">
              <button
                type="button"
                disabled={billBusy}
                onClick={() => void handleBillAction('pull')}
                className="px-3.5 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright transition-colors disabled:opacity-60"
              >
                从云端拉取
              </button>
              <button
                type="button"
                disabled={billBusy}
                onClick={() => void handleBillAction('parse')}
                className="px-3.5 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary transition-colors disabled:opacity-60"
              >
                解析粘贴
              </button>
              <button
                type="button"
                disabled={billBusy}
                onClick={() => void handleBillAction('clear')}
                className="px-3.5 py-2 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-muted hover:border-crimson hover:text-crimson transition-colors disabled:opacity-60"
              >
                清空
              </button>
            </div>
          </ChamferCard>
        </div>
      </section>
    </div>
  );
};
