import React from 'react';
import { Link } from 'react-router-dom';
import {
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  QrCode,
  RefreshCw,
  Search,
  Sun,
} from 'lucide-react';
import { getBootConfig } from '../api/client';
import { BRAND_META } from '../data/mockData';

export interface TopCommandBarProps {
  readonly sectionCode: string;
  readonly pageLabel: string;
  readonly clock: string;
  readonly latencyMs: number;
  readonly botName?: string;
  readonly botOnline?: boolean;
  readonly userRole?: 'admin' | 'observer';
  readonly darkMode: boolean;
  readonly onToggleDark: () => void;
  readonly onOpenCommand: () => void;
  readonly onOpenQr: () => void;
  readonly onRefresh: () => void;
  readonly onOpenMobileMenu: () => void;
}

export const TopCommandBar: React.FC<TopCommandBarProps> = ({
  sectionCode,
  pageLabel,
  clock,
  latencyMs,
  botName = BRAND_META.name,
  botOnline = true,
  userRole = 'admin',
  darkMode,
  onToggleDark,
  onOpenCommand,
  onOpenQr,
  onRefresh,
  onOpenMobileMenu,
}) => {
  const boot = getBootConfig();
  return (
    <header className="sticky top-0 z-40 h-16 bg-surface-lowest/76 dark:bg-obsidian/84 backdrop-blur-xl border-b border-primary/15 dark:border-outline/30 shadow-[0_4px_24px_rgba(0,85,211,0.05)]">
      <div className="h-full px-3 sm:px-5 flex items-center justify-between gap-3">
        {/* Left: Hamburger (mobile) + Logo + Single-line Breadcrumb */}
        <div className="flex items-center gap-2.5 sm:gap-3.5 min-w-0 shrink-0">
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="打开导航菜单"
            className="lg:hidden inline-flex items-center justify-center w-9 h-9 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian-soft text-ink dark:text-surface-lowest hover:border-primary transition-colors shrink-0"
          >
            <Menu className="w-4 h-4" />
          </button>

          <Link
            to="/"
            className="flex items-center gap-2.5 group shrink-0 whitespace-nowrap"
          >
            <span className="relative flex items-center justify-center w-9 h-9 rounded-md klein-monolith text-on-primary shadow-sm shrink-0">
              <svg viewBox="0 0 32 32" className="w-5 h-5" fill="none">
                <path
                  d="M16 3.5L26.8 9.8V22.2L16 28.5L5.2 22.2V9.8L16 3.5Z"
                  stroke="currentColor"
                  strokeWidth="1.7"
                />
                <circle cx="16" cy="16" r="4.2" stroke="currentColor" strokeWidth="1.6" />
                <path d="M16 8V11.5M16 20.5V24M8.5 16H11.5M20.5 16H23.5" stroke="currentColor" strokeWidth="1.4" />
              </svg>
            </span>
            <span className="flex items-center gap-2 whitespace-nowrap">
              <strong className="text-[16px] font-bold tracking-tight text-ink dark:text-surface-lowest group-hover:text-primary transition-colors">
                {botName}
              </strong>
              <span className="hidden sm:inline-flex items-center font-mono text-[10px] font-semibold tracking-[0.14em] px-1.5 py-0.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian-soft text-ink-secondary dark:text-outline-soft whitespace-nowrap">
                [ {BRAND_META.code} ]
              </span>
            </span>
          </Link>

          <div className="hidden xl:flex items-center gap-2 pl-3 ml-1 border-l border-outline-soft dark:border-outline/30 whitespace-nowrap shrink-0">
            <span className="w-1.5 h-1.5 bg-primary rotate-45 shrink-0" aria-hidden="true" />
            <span className="font-mono text-[11px] font-semibold tracking-[0.1em] text-ink-muted">
              {sectionCode} //
            </span>
            <span className="text-xs font-semibold text-ink dark:text-surface-lowest">
              {pageLabel}
            </span>
          </div>
        </div>

        {/* Center: Command Palette Trigger */}
        <button
          type="button"
          onClick={onOpenCommand}
          className="hidden md:flex items-center gap-2.5 flex-1 max-w-md h-9 px-3 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-low/80 dark:bg-obsidian-soft/80 text-ink-muted hover:border-primary hover:text-ink dark:hover:text-surface-lowest transition-colors min-w-0"
        >
          <Search className="w-3.5 h-3.5 text-primary shrink-0" />
          <span className="text-xs truncate">搜索模块、清漪子面板或集群节点…</span>
          <kbd className="ml-auto font-mono text-[10px] px-1.5 py-0.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian text-ink-secondary dark:text-outline-soft whitespace-nowrap shrink-0">
            Ctrl K
          </kbd>
        </button>

        {/* Right: Status + Clock + Actions (Strictly single-line, zero wrap) */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <button
            type="button"
            onClick={onOpenCommand}
            aria-label="搜索功能"
            className="md:hidden inline-flex items-center justify-center w-9 h-9 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian-soft text-ink-secondary hover:border-primary shrink-0"
          >
            <Search className="w-4 h-4" />
          </button>

          <div className="inline-flex items-center gap-2 h-9 px-2.5 rounded-md border border-primary/20 bg-primary-soft/80 dark:bg-primary/20 text-primary dark:text-secondary-bright whitespace-nowrap shrink-0">
            <span className="relative flex h-2 w-2 shrink-0">
              <span className={`animate-ping absolute inline-flex h-full w-full rounded-full opacity-75 ${botOnline ? 'bg-emerald' : 'bg-amber'}`} />
              <span className={`relative inline-flex rounded-full h-2 w-2 ${botOnline ? 'bg-emerald' : 'bg-amber'}`} />
            </span>
            <span className="font-mono text-[11px] font-semibold">
              {botOnline ? (latencyMs > 0 ? `在线 · ${latencyMs}ms` : '在线') : '待连接'}
            </span>
            {userRole === 'observer' ? (
              <span className="font-mono text-[9.5px] px-1 py-0.5 rounded-xs bg-amber-soft text-amber font-bold">
                只读
              </span>
            ) : null}
          </div>

          <time className="hidden xl:inline-flex items-center h-9 px-2.5 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian-soft font-mono text-xs font-medium text-ink dark:text-surface-lowest tabular-nums whitespace-nowrap shrink-0">
            {clock}
          </time>

          <button
            type="button"
            onClick={onToggleDark}
            title={darkMode ? '切换圣洁蓝白浅色模式' : '切换夜间护眼模式'}
            className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-ink-secondary dark:text-outline-soft hover:border-primary hover:text-primary transition-colors shrink-0"
          >
            {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
          </button>

          {boot.production ? (
            <a
              href={boot.chatUrl}
              title="打开独立 PWA 永不断联直连私聊窗口"
              className="inline-flex items-center gap-1.5 h-9 px-3 rounded-md klein-monolith text-on-primary text-xs font-bold shadow-sm hover:brightness-105 transition-all whitespace-nowrap shrink-0"
            >
              <MessageSquare className="w-3.5 h-3.5 shrink-0" />
              <span>直连 PWA</span>
            </a>
          ) : (
            <Link
              to="/chat"
              title="打开独立 PWA 永不断联直连私聊窗口"
              className="inline-flex items-center gap-1.5 h-9 px-3 rounded-md klein-monolith text-on-primary text-xs font-bold shadow-sm hover:brightness-105 transition-all whitespace-nowrap shrink-0"
            >
              <MessageSquare className="w-3.5 h-3.5 shrink-0" />
              <span>直连 PWA</span>
            </Link>
          )}

          <button
            type="button"
            onClick={onRefresh}
            title="刷新当前模块"
            className="hidden sm:inline-flex items-center justify-center w-9 h-9 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-ink-secondary dark:text-outline-soft hover:border-primary hover:text-primary transition-colors shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>

          <button
            type="button"
            onClick={onOpenQr}
            title="QQ 扫码登录状态"
            className="inline-flex items-center gap-1.5 h-9 px-2.5 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary transition-colors whitespace-nowrap shrink-0"
          >
            <QrCode className="w-3.5 h-3.5 text-primary shrink-0" />
            <span className="hidden sm:inline">QQ</span>
          </button>

          {boot.production ? (
            <a
              href={boot.logoutUrl}
              title="退出登录"
              aria-label="退出登录"
              className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-ink-secondary dark:text-outline-soft hover:border-crimson hover:text-crimson transition-colors shrink-0"
            >
              <LogOut className="w-3.5 h-3.5" />
            </a>
          ) : (
            <Link
              to="/login"
              title="切换账号 / 登录页"
              aria-label="退出登录"
              className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-ink-secondary dark:text-outline-soft hover:border-crimson hover:text-crimson transition-colors shrink-0"
            >
              <LogOut className="w-3.5 h-3.5" />
            </Link>
          )}
        </div>
      </div>
    </header>
  );
};
