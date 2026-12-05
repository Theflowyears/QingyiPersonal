import React from 'react';
import { type ToastMessage } from '../hooks/useConsoleStore';

export interface ToastStackProps {
  readonly toasts: readonly ToastMessage[];
}

export const ToastStack: React.FC<ToastStackProps> = ({ toasts }) => {
  if (toasts.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="fixed right-4 bottom-20 lg:bottom-5 z-50 flex flex-col items-end gap-2 pointer-events-none max-w-[calc(100vw-2rem)]"
    >
      {toasts.map((t) => {
        const barColor =
          t.tone === 'ok'
            ? 'bg-emerald'
            : t.tone === 'err'
            ? 'bg-crimson'
            : 'bg-primary';
        return (
          <div
            key={t.id}
            className="pointer-events-auto flex items-center gap-2.5 bg-obsidian text-on-primary dark:bg-surface-lowest dark:text-obsidian border border-obsidian-soft dark:border-outline-soft px-3.5 py-2.5 rounded-sm shadow-xl font-mono text-xs animate-page-reveal"
          >
            <span className={`w-1.5 h-3.5 ${barColor} shrink-0`} />
            <span>{t.text}</span>
          </div>
        );
      })}
    </div>
  );
};
