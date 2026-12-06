import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, Search, X } from 'lucide-react';
import { type StickerItem } from '../data/mockData';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';

export interface EmojisPageProps {
  readonly store: ConsoleStore;
}

export const EmojisPage: React.FC<EmojisPageProps> = ({ store }) => {
  const [srcFilter, setSrcFilter] = useState<string>('');
  const [stkQuery, setStkQuery] = useState('');
  const [builtinQuery, setBuiltinQuery] = useState('');
  const [stkCollapsed, setStkCollapsed] = useState(false);
  const [builtinCollapsed, setBuiltinCollapsed] = useState(false);
  const [activeSticker, setActiveSticker] = useState<StickerItem | null>(null);
  const [editMeaning, setEditMeaning] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);

  const filteredStickers = useMemo(() => {
    return store.stickers.filter((s) => {
      if (srcFilter === '已校准' && !s.calibrated) return false;
      if (srcFilter && srcFilter !== '已校准' && s.source !== srcFilter) return false;
      if (stkQuery.trim()) {
        const q = stkQuery.trim().toLowerCase();
        return (
          s.title.toLowerCase().includes(q) ||
          s.meaning.toLowerCase().includes(q) ||
          s.tags.some((t) => t.toLowerCase().includes(q))
        );
      }
      return true;
    });
  }, [store.stickers, srcFilter, stkQuery]);

  const filteredBuiltin = useMemo(() => {
    const q = builtinQuery.trim();
    return q ? store.builtinEmojis.filter((e) => e.name.includes(q)) : store.builtinEmojis;
  }, [builtinQuery, store.builtinEmojis]);

  const openLightbox = (s: StickerItem) => {
    setActiveSticker(s);
    setEditMeaning(s.meaning);
    setConfirmDelete(false);
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="SEC-06"
        enTitle="Stickers"
        variant="wings"
        title="表情库与斗图认知校准"
        subtitle="群聊收集与 QQ 收藏按内容自动去重，点击任意表情即可在灯箱中审阅、人工校准或安全移入回收目录。"
        right={
          <div className="inline-flex items-center gap-3 px-4 py-2 rounded-sm klein-monolith text-on-primary shadow-monolith font-mono text-xs">
            <span>已校准 {store.stickers.filter((x) => x.calibrated).length} / {store.stickers.length}</span>
            <span className="px-1.5 py-0.5 rounded-sm bg-on-primary/20 font-bold">
              {store.stickers.length ? Math.round((store.stickers.filter((x) => x.calibrated).length / store.stickers.length) * 100) : 0}%
            </span>
          </div>
        }
      />

      <ChamferCard crosshair className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
              她的斗图库 · {store.stickers.length} 张（已校准 {store.stickers.filter((x) => x.calibrated).length}）
            </h3>
            <p className="text-xs text-ink-muted mt-0.5">
              蓝色角点表示已完成人工语义校准，点击卡片弹出灯箱。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian">
              <Search className="w-3.5 h-3.5 text-ink-muted" />
              <input
                type="text"
                value={stkQuery}
                onChange={(e) => setStkQuery(e.target.value)}
                placeholder="搜标签、含义…"
                className="bg-transparent text-xs text-ink dark:text-surface-lowest focus:outline-none w-36"
              />
            </div>
            {['', 'QQ收藏', '群里', '已校准'].map((f) => (
              <button
                key={f || 'all'}
                type="button"
                onClick={() => setSrcFilter(f)}
                className={`px-2.5 py-1.5 rounded-sm font-mono text-[11px] font-semibold border transition-colors ${
                  srcFilter === f
                    ? 'bg-primary text-on-primary border-primary'
                    : 'bg-surface-low dark:bg-obsidian border-outline-soft dark:border-outline/40 text-ink-secondary'
                }`}
              >
                {f || '全部来源'}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setStkCollapsed((c) => !c)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary"
            >
              {stkCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
              <span>{stkCollapsed ? '展开' : '折叠'}</span>
            </button>
          </div>
        </div>

        {!stkCollapsed ? (
          <div className="max-h-[460px] overflow-y-auto pr-1">
            {!store.initialLoaded ? (
              <div className="py-12 text-center font-mono text-xs text-ink-muted">正在加载表情图库…</div>
            ) : filteredStickers.length === 0 ? (
              <div className="py-12 text-center font-mono text-xs text-ink-muted">当前筛选下暂无表情图</div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3.5">
                {filteredStickers.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => openLightbox(s)}
                    className="group relative p-4 rounded-sm border border-primary/18 dark:border-outline/30 bg-surface-lowest/85 dark:bg-obsidian chamfer-sm hover:border-primary hover:-translate-y-1 hover:shadow-sanctum-lg transition-all text-center flex flex-col items-center gap-2 overflow-hidden"
                  >
                    <span aria-hidden="true" className="absolute top-1.5 left-1.5 w-2 h-2 border-t border-l border-primary/45" />
                    <span aria-hidden="true" className="absolute bottom-1.5 right-1.5 w-2 h-2 border-b border-r border-primary/45" />
                    {s.calibrated ? (
                      <span
                        title="已人工校准"
                        className="absolute top-2.5 right-2.5 w-2 h-2 rounded-full bg-primary shadow-[0_0_8px_rgba(26,109,255,0.6)]"
                      />
                    ) : null}
                    <span className="font-mono text-[9px] tracking-[0.16em] text-ink-muted uppercase">
                      {s.id.slice(0, 8)}
                    </span>
                    {s.imageUrl ? (
                      <img
                        src={s.imageUrl}
                        alt={s.title}
                        loading="lazy"
                        className="w-16 h-16 object-contain rounded-sm my-1 group-hover:scale-105 transition-transform"
                      />
                    ) : (
                      <span className="text-4xl leading-none my-1 group-hover:scale-110 transition-transform">{s.emoji}</span>
                    )}
                    <span className="text-xs font-bold text-ink dark:text-surface-lowest truncate w-full">
                      {s.title}
                    </span>
                    <span className="font-mono text-[9.5px] px-2 py-0.5 rounded-sm bg-primary-soft/75 dark:bg-primary/20 text-primary dark:text-secondary-bright font-semibold">
                      {s.source}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        ) : null}
      </ChamferCard>

      <ChamferCard className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
              内置 QQ 表情 · BUILT-IN ({store.builtinEmojis.length})
            </h3>
            <p className="text-xs text-ink-muted mt-0.5">走原生文字表情码，与斗图图片库相互独立。</p>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={builtinQuery}
              onChange={(e) => setBuiltinQuery(e.target.value)}
              placeholder="搜索表情名…"
              className="px-3 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
            />
            <button
              type="button"
              onClick={() => setBuiltinCollapsed((c) => !c)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary"
            >
              {builtinCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
              <span>{builtinCollapsed ? '展开' : '折叠'}</span>
            </button>
          </div>
        </div>
        {!builtinCollapsed ? (
          <div className="max-h-[260px] overflow-y-auto pr-1">
            <div className="grid grid-cols-3 sm:grid-cols-6 lg:grid-cols-12 gap-2.5">
              {filteredBuiltin.map((e) => (
                <div
                  key={e.id}
                  className="p-2.5 rounded-sm border border-outline-soft/75 dark:border-outline/25 bg-surface-low/60 dark:bg-obsidian flex flex-col items-center gap-1"
                >
                  <span className="text-2xl">{e.glyph}</span>
                  <span className="font-mono text-[10px] text-ink-secondary dark:text-outline-soft truncate w-full text-center">
                    {e.name}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </ChamferCard>

      {/* Lightbox Modal */}
      {activeSticker ? (
        <div
          onClick={(e) => {
            if (e.target === e.currentTarget) setActiveSticker(null);
          }}
          className="fixed inset-0 z-50 bg-obsidian/45 backdrop-blur-sm flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="w-full max-w-lg bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft dark:border-outline/40 rounded-md shadow-2xl overflow-hidden">
            <div className="h-[3px] bg-gradient-to-r from-primary via-secondary-bright to-crimson" />
            <div className="flex items-center justify-between px-5 py-4 border-b border-outline-soft dark:border-outline/30">
              <EditorialTag label={`STICKER // ${activeSticker.id.toUpperCase()}`} accent="primary" />
              <button
                type="button"
                onClick={() => setActiveSticker(null)}
                className="p-1 text-ink-muted hover:text-primary"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div className="flex items-center gap-4">
                <div className="w-24 h-24 rounded-md border border-outline-soft bg-surface-low dark:bg-obsidian flex items-center justify-center text-5xl shrink-0 overflow-hidden">
                  {activeSticker.imageUrl ? (
                    <img
                      src={activeSticker.imageUrl}
                      alt={activeSticker.title}
                      className="w-full h-full object-contain p-1"
                    />
                  ) : (
                    activeSticker.emoji
                  )}
                </div>
                <div className="min-w-0">
                  <h4 className="text-base font-bold text-ink dark:text-surface-lowest">
                    {activeSticker.title}
                  </h4>
                  <div className="font-mono text-[11px] text-ink-muted mt-1">
                    来源：{activeSticker.source} · 入库：{activeSticker.addedAt}
                  </div>
                  <div className="flex flex-wrap gap-1.5 mt-2">
                    {activeSticker.tags.map((t) => (
                      <span
                        key={t}
                        className="font-mono text-[10px] px-2 py-0.5 rounded-sm bg-primary-soft text-primary font-semibold"
                      >
                        #{t}
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              <label className="block text-xs">
                <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">
                  她对这张图的理解（保存后下次立即生效）
                </span>
                <textarea
                  rows={3}
                  value={editMeaning}
                  onChange={(e) => setEditMeaning(e.target.value)}
                  className="w-full p-3 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
                />
              </label>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    store.calibrateSticker(activeSticker.id, editMeaning);
                    setActiveSticker(null);
                  }}
                  className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
                >
                  保存这条理解
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete((v) => !v)}
                  className="px-3.5 py-2 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-crimson hover:text-crimson"
                >
                  从库里删掉这张
                </button>
              </div>

              {confirmDelete ? (
                <div className="p-3 rounded-sm bg-crimson-soft border border-crimson/35 space-y-2 text-xs">
                  <div className="font-bold text-crimson">确认删掉这张？（文件移入回收目录可恢复）</div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        store.removeSticker(activeSticker.id);
                        setActiveSticker(null);
                      }}
                      className="px-3 py-1.5 rounded-sm bg-crimson text-on-primary font-bold"
                    >
                      确认移入回收目录
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDelete(false)}
                      className="px-3 py-1.5 rounded-sm bg-surface-lowest border border-outline-soft text-ink"
                    >
                      取消
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
};
