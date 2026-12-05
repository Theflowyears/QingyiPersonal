import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Activity, LayoutGrid, MessageCircle, MoreHorizontal, Radio } from 'lucide-react';
import { getBootConfig } from '../api/client';

export interface MobileBottomNavProps {
  readonly onOpenMore: () => void;
}

export const MobileBottomNav: React.FC<MobileBottomNavProps> = ({ onOpenMore }) => {
  const { pathname } = useLocation();
  const boot = getBootConfig();

  const tabClass = (active: boolean) =>
    `relative flex flex-col items-center justify-center gap-1 text-[11px] font-semibold transition-colors ${
      active
        ? 'text-primary dark:text-secondary-bright bg-primary-soft/60 dark:bg-primary/15'
        : 'text-ink-muted hover:text-ink dark:hover:text-surface-lowest'
    }`;

  return (
    <nav
      aria-label="移动端快捷导航"
      className="lg:hidden fixed bottom-0 inset-x-0 z-40 h-16 bg-surface-lowest/95 dark:bg-obsidian/95 backdrop-blur-md border-t border-outline-soft dark:border-outline/30 grid grid-cols-5"
    >
      <Link to="/" className={tabClass(pathname === '/')}>
        {pathname === '/' ? <span className="absolute top-0 inset-x-3 h-[2.5px] bg-primary dark:bg-secondary-bright" /> : null}
        <LayoutGrid className="w-4 h-4" />
        <span>总览</span>
      </Link>
      <Link to="/qingyi" className={tabClass(pathname === '/qingyi')}>
        {pathname === '/qingyi' ? <span className="absolute top-0 inset-x-3 h-[2.5px] bg-primary dark:bg-secondary-bright" /> : null}
        <Radio className="w-4 h-4" />
        <span>推进</span>
      </Link>
      {boot.production ? (
        <a
          href={boot.chatUrl}
          className="relative flex flex-col items-center justify-center gap-1 text-[11px] font-bold text-primary dark:text-secondary-bright"
        >
          <span className="inline-flex items-center justify-center w-8 h-7 rounded-md klein-monolith text-on-primary shadow-sm">
            <MessageCircle className="w-4 h-4" />
          </span>
          <span>直连</span>
        </a>
      ) : (
        <Link to="/chat" className={tabClass(pathname === '/chat')}>
          {pathname === '/chat' ? <span className="absolute top-0 inset-x-3 h-[2.5px] bg-primary dark:bg-secondary-bright" /> : null}
          <MessageCircle className="w-4 h-4" />
          <span>直连</span>
        </Link>
      )}
      <Link to="/monitor" className={tabClass(pathname === '/monitor')}>
        {pathname === '/monitor' ? <span className="absolute top-0 inset-x-3 h-[2.5px] bg-primary dark:bg-secondary-bright" /> : null}
        <Activity className="w-4 h-4" />
        <span>监控</span>
      </Link>
      <button
        type="button"
        onClick={onOpenMore}
        className="flex flex-col items-center justify-center gap-1 text-[11px] font-semibold text-ink-muted hover:text-primary transition-colors"
      >
        <MoreHorizontal className="w-4 h-4" />
        <span>更多</span>
      </button>
    </nav>
  );
};
