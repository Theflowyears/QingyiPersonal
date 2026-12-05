import React, { useEffect, useRef } from 'react';
import { ArrowRight, Search } from 'lucide-react';
import { type CommandItem } from '../data/mockData';

export interface CommandPaletteModalProps {
  readonly open: boolean;
  readonly query: string;
  readonly activeIndex: number;
  readonly items: readonly CommandItem[];
  readonly onChangeQuery: (q: string) => void;
  readonly onHoverIndex: (i: number) => void;
  readonly onSelect: (item: CommandItem) => void;
  readonly onClose: () => void;
}

export const CommandPaletteModal: React.FC<CommandPaletteModalProps> = ({
  open,
  query,
  activeIndex,
  items,
  onChangeQuery,
  onHoverIndex,
  onSelect,
  onClose,
}) => {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      window.setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  if (!open) return null;

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-50 bg-obsidian/45 backdrop-blur-sm flex items-start justify-center pt-[12vh] px-4"
      role="dialog"
      aria-modal="true"
      aria-label="全局命令面板"
    >
      <div className="w-full max-w-xl bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft dark:border-outline/40 rounded-md shadow-2xl overflow-hidden">
        <div className="h-[3px] w-full bg-gradient-to-r from-primary via-secondary-bright to-obsidian" />
        <div className="flex items-center gap-3 px-4 py-3 border-b border-outline-soft dark:border-outline/30">
          <Search className="w-4 h-4 text-primary shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => onChangeQuery(e.target.value)}
            placeholder="搜索页面、清漪子面板（影子 / 控制 / 记忆 / 模型 / 部署）…"
            className="flex-1 bg-transparent text-sm text-ink dark:text-surface-lowest placeholder:text-ink-muted focus:outline-none min-w-0"
          />
          <button
            type="button"
            onClick={onClose}
            className="font-mono text-[10px] font-semibold px-2 py-1 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink-secondary hover:text-primary"
          >
            ESC
          </button>
        </div>

        <div className="max-h-80 overflow-y-auto p-2 space-y-1">
          {items.length === 0 ? (
            <div className="py-10 text-center font-mono text-xs text-ink-muted">
              未匹配到模块或指令
            </div>
          ) : (
            items.map((item, idx) => {
              const active = idx === activeIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  onMouseEnter={() => onHoverIndex(idx)}
                  onClick={() => onSelect(item)}
                  className={`w-full flex items-center justify-between gap-3 px-3 py-2.5 rounded-md text-left transition-colors ${
                    active
                      ? 'bg-primary-soft dark:bg-primary/20 text-primary dark:text-secondary-bright'
                      : 'text-ink dark:text-surface-lowest hover:bg-surface-low dark:hover:bg-obsidian'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded-sm bg-obsidian text-on-primary dark:bg-primary-bright shrink-0">
                        {item.sectionCode}
                      </span>
                      <span className="text-sm font-semibold truncate">{item.title}</span>
                    </div>
                    <div className="text-xs text-ink-muted truncate mt-0.5">{item.subtitle}</div>
                  </div>
                  <ArrowRight className="w-4 h-4 shrink-0 opacity-70" />
                </button>
              );
            })
          )}
        </div>

        <div className="flex items-center justify-between px-4 py-2 border-t border-outline-soft dark:border-outline/30 bg-surface-low dark:bg-obsidian font-mono text-[10px] text-ink-muted">
          <span>↑↓ 选择 · ENTER 跳转 · ESC 关闭</span>
          <span>PRTS // COMMAND DECK</span>
        </div>
      </div>
    </div>
  );
};
