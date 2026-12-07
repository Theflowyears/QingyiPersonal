import React, { useEffect, useState } from 'react';
import { Play } from 'lucide-react';
import { apiFetch, getBootConfig } from '../api/client';
import { STYLE_BOOKS, STYLE_TOOLS } from '../data/mockData';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner, SectionHeader } from '../components/SanctumDecor';

export interface StylePageProps {
  readonly store: ConsoleStore;
}

interface BookRow {
  readonly key: string;
  readonly name: string;
  readonly author: string;
}

interface ToolRow {
  readonly id: string;
  readonly name: string;
  readonly scope: string;
  readonly desc: string;
}

export const StylePage: React.FC<StylePageProps> = ({ store }) => {
  const isProd = getBootConfig().production;
  const [loading, setLoading] = useState(isProd);
  const [books, setBooks] = useState<BookRow[]>(isProd ? [] : [...STYLE_BOOKS]);
  const [tools, setTools] = useState<ToolRow[]>(isProd ? [] : [...STYLE_TOOLS]);
  const [selectedBook, setSelectedBook] = useState<string>(isProd ? '' : STYLE_BOOKS[0].key);
  const [humanLevel, setHumanLevel] = useState<number>(3);
  const [toolPick, setToolPick] = useState<string>(isProd ? '' : STYLE_TOOLS[0].id);
  const [toolQuery, setToolQuery] = useState('');
  const [toolOut, setToolOut] = useState<string>(isProd ? '选择工具并输入测试内容，点击「试跑」查看真实返回。' : '[SEARCH · 214ms] 示例工具回执。');
  const [toolBusy, setToolBusy] = useState(false);
  const [promptScope, setPromptScope] = useState<'group' | 'dm'>('group');
  const [promptSnapshot, setPromptSnapshot] = useState<string>('');

  const humanLevelSpecs = [
    null,
    {
      tick: '惜字',
      label: '1 极简惜字',
      short: '38%',
      mid: '38%',
      long: '16%',
      silent: '8%',
      summary: '偏高冷克制：高频回十个字以内短句，偶尔略过不感兴趣的话题',
    },
    {
      tick: '安静',
      label: '2 偏安静',
      short: '24%',
      mid: '44%',
      long: '25%',
      silent: '7%',
      summary: '轻声简答：以一两句完整回复为主，不主动展开长聊',
    },
    {
      tick: '平衡',
      label: '3 自然平衡（推荐）',
      short: '14%',
      mid: '46%',
      long: '34%',
      silent: '6%',
      summary: '默认真人节奏：短中长自然穿插，该收就收、有梗才展开',
    },
    {
      tick: '健谈',
      label: '4 活泼健谈',
      short: '10%',
      mid: '42%',
      long: '42%',
      silent: '6%',
      summary: '积极接梗：更愿意补充细节、顺着话题吐槽两三句',
    },
    {
      tick: '话痨',
      label: '5 话痨模式',
      short: '8%',
      mid: '36%',
      long: '50%',
      silent: '6%',
      summary: '高频展开：一半概率说三四十字带细节小吐槽，气氛最活跃',
    },
  ] as const;
  const activeHumanSpec = humanLevelSpecs[humanLevel] ?? humanLevelSpecs[3]!;
  const humanLabels = ['', '1 极简惜字', '2 偏安静', '3 自然平衡', '4 活泼健谈', '5 话痨模式'];

  useEffect(() => {
    if (!store.backendLive) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    Promise.allSettled([
      apiFetch<{ default_book?: string; books?: Array<{ key: string; name: string; attrs?: string[] }> }>('/admin/api/bot/style'),
      apiFetch<{ talk_level?: number }>('/admin/api/bot/human'),
      apiFetch<{ tools?: Array<{ key: string; name: string; scope: string; desc: string }> }>('/admin/api/bot/tools'),
    ]).then(([stRes, huRes, tlRes]) => {
      if (cancelled) return;
      if (stRes.status === 'fulfilled' && stRes.value) {
        if (stRes.value.default_book) setSelectedBook(stRes.value.default_book);
        if (Array.isArray(stRes.value.books)) {
          setBooks(
            stRes.value.books.map((b) => ({
              key: b.key,
              name: b.name,
              author: Array.isArray(b.attrs) && b.attrs.length ? b.attrs.join(' · ') : '语料指纹',
            })),
          );
        }
      }
      if (huRes.status === 'fulfilled' && huRes.value?.talk_level) {
        setHumanLevel(Number(huRes.value.talk_level));
      }
      if (tlRes.status === 'fulfilled' && Array.isArray(tlRes.value?.tools)) {
        const mapped = tlRes.value.tools.map((t) => ({
          id: t.key,
          name: t.name,
          scope: t.scope.toUpperCase(),
          desc: t.desc,
        }));
        setTools(mapped);
        if (mapped.length > 0) setToolPick(mapped[0].id);
      }
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [store.backendLive]);

  useEffect(() => {
    if (!store.backendLive) return;
    let cancelled = false;
    apiFetch<{ prompt?: string; block?: string | unknown[]; total_chars?: number | null }>(
      '/admin/api/bot/style/preview',
      { method: 'POST', body: { scope: promptScope, mode: 'chat' }, csrf: false },
    )
      .then((res) => {
        if (cancelled) return;
        if (typeof res?.prompt === 'string' && res.prompt.trim()) {
          setPromptSnapshot(res.prompt);
        } else if (typeof res?.block === 'string' && res.block.trim()) {
          setPromptSnapshot(res.block);
        }
      })
      .catch(() => {
        // fallback template shown below
      });
    return () => {
      cancelled = true;
    };
  }, [store.backendLive, promptScope, selectedBook]);

  const handleSelectBook = async (b: BookRow) => {
    setSelectedBook(b.key);
    if (store.backendLive) {
      try {
        await apiFetch('/admin/api/bot/style', {
          method: 'POST',
          body: { default_book: b.key, enabled: true },
          csrf: false,
        });
        store.pushToast(`已切换文风指纹至：${b.name}`, 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '切换文风失败', 'err');
        return;
      }
    }
    store.pushToast(`已切换文风指纹至：${b.name}`, 'ok');
  };

  const handleSaveHuman = async () => {
    if (store.backendLive) {
      try {
        await apiFetch('/admin/api/bot/human', {
          method: 'POST',
          body: { talk_level: humanLevel },
          csrf: false,
        });
        store.pushToast(`已保存人味档位：${humanLabels[humanLevel]}`, 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '保存失败', 'err');
        return;
      }
    }
    store.pushToast(`已保存人味档位：${humanLabels[humanLevel]}`, 'ok');
  };

  const handleRunTool = async () => {
    if (store.backendLive) {
      setToolBusy(true);
      try {
        const res = await apiFetch<{ ok?: boolean; text?: string; error?: string; seconds?: number }>(
          '/admin/api/bot/tools/test',
          { method: 'POST', body: { tool: toolPick, query: toolQuery }, csrf: false, timeoutMs: 45000 },
        );
        const dur = res.seconds != null ? `${res.seconds.toFixed(2)}s` : 'DONE';
        setToolOut(`[${toolPick.toUpperCase()} · ${dur}] ${res.text || res.error || '完成'}`);
        store.pushToast(res.ok ? '工具试跑完成' : '工具返回异常', res.ok ? 'ok' : 'err');
      } catch (e) {
        const msg = e instanceof Error ? e.message : '试跑失败';
        setToolOut(`[ERROR] ${msg}`);
        store.pushToast(msg, 'err');
      } finally {
        setToolBusy(false);
      }
      return;
    }
    setToolOut(
      `[${toolPick.toUpperCase()} · ${140 + Math.floor(Math.random() * 120)}ms] 执行「${toolQuery}」成功 · 已注入上下文工具回执。`,
    );
    store.pushToast('工具试跑完成', 'ok');
  };

  return (
    <div className="animate-page-reveal space-y-7">
      <PageBanner
        secCode="SEC-08"
        enTitle="Stylometry"
        variant="archive"
        title="文风指纹、工具箱与提示词快照"
        subtitle="管理人格文风语料书单、拟人化话痨程度、真实工具调用试跑与每轮落盘的真实提示词快照。"
      />

      <section className="space-y-4">
        <SectionHeader index="01" title="文风语料与拟人化策略" enCode="CORPUS & HUMAN-LIKE" />
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-stretch">
          <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between gap-3">
            <div className="space-y-3">
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                参考指纹书单 · REFERENCE BOOKS
              </h3>
              <div className="space-y-2 max-h-[240px] overflow-y-auto pr-1">
                {loading ? (
                  <div className="py-8 text-center font-mono text-xs text-ink-muted">正在加载文风书单…</div>
                ) : books.length === 0 ? (
                  <div className="py-8 text-center font-mono text-xs text-ink-muted">暂未配置文风参考书单</div>
                ) : (
                  books.map((b) => {
                    const on = selectedBook === b.key;
                    return (
                      <button
                        key={b.key}
                        type="button"
                        onClick={() => void handleSelectBook(b)}
                        className={`w-full flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-sm border text-left transition-all ${
                          on
                            ? 'bg-primary text-on-primary border-primary shadow-monolith'
                            : 'bg-surface-low dark:bg-obsidian border-primary/15 dark:border-outline/25 text-ink dark:text-surface-lowest hover:border-primary/50'
                        }`}
                      >
                        <div className="min-w-0">
                          <span className="font-mono text-[10px] font-bold mr-2 opacity-85">{b.key}</span>
                          <span className="text-xs font-bold">{b.name}</span>
                        </div>
                        <span className={`font-mono text-[10px] shrink-0 ${on ? 'text-on-primary/80' : 'text-ink-muted'}`}>
                          {b.author}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
            <div className="font-mono text-[10px] text-ink-muted pt-2 border-t border-primary/10">
              STYLE INJECTION ACTIVE · 热切换无需重启
            </div>
          </ChamferCard>

          <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between gap-3">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                  人味调节 · VOICE RHYTHM
                </h3>
                <strong className="font-mono text-xs text-primary dark:text-secondary-bright">
                  {activeHumanSpec.label}
                </strong>
              </div>
              {/* Live Reactive Double-Curve Voice Rhythm Visualizer */}
              <div className="rounded-sm bg-surface-low/90 dark:bg-obsidian border border-primary/15 p-2">
                <svg viewBox="0 0 360 56" className="w-full h-11 text-primary dark:text-secondary-bright" fill="none">
                  <line x1="0" y1="28" x2="360" y2="28" stroke="currentColor" strokeOpacity="0.16" strokeDasharray="3 4" />
                  <path
                    d={`M 0 28 Q 45 ${28 - humanLevel * 4.2}, 90 28 T 180 28 T 270 28 T 360 28`}
                    stroke="currentColor"
                    strokeWidth="2"
                  />
                  <path
                    d={`M 0 28 Q 30 ${28 + humanLevel * 3.5}, 60 28 T 120 28 T 180 28 T 240 28 T 300 28 T 360 28`}
                    stroke="currentColor"
                    strokeOpacity="0.4"
                    strokeWidth="1.2"
                    strokeDasharray="4 4"
                  />
                </svg>
              </div>
              <div>
                <input
                  type="range"
                  min={1}
                  max={5}
                  step={1}
                  value={humanLevel}
                  onChange={(e) => setHumanLevel(Number(e.target.value))}
                  className="w-full accent-primary cursor-pointer"
                />
                <div className="grid grid-cols-5 gap-1 mt-1">
                  {[1, 2, 3, 4, 5].map((lv) => {
                    const spec = humanLevelSpecs[lv]!;
                    const on = humanLevel === lv;
                    return (
                      <button
                        key={lv}
                        type="button"
                        onClick={() => setHumanLevel(lv)}
                        className={`py-1 rounded-sm font-mono text-[10px] transition-colors ${
                          on
                            ? 'bg-primary text-on-primary font-bold'
                            : 'text-ink-muted hover:text-primary hover:bg-primary-soft/40'
                        }`}
                      >
                        {lv} {spec.tick}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 p-2.5 space-y-2">
                <div className="font-mono text-[10px] text-ink-muted">
                  调节群聊回复篇幅与沉默概率（私聊保持 1~3 句真人节奏）
                </div>
                <div className="grid grid-cols-4 gap-1.5 font-mono text-center">
                  <div className="px-1.5 py-1 rounded-sm bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft/60">
                    <div className="text-[9.5px] text-ink-muted">短句 ≤10字</div>
                    <div className="text-xs font-bold text-ink dark:text-surface-lowest">{activeHumanSpec.short}</div>
                  </div>
                  <div className="px-1.5 py-1 rounded-sm bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft/60">
                    <div className="text-[9.5px] text-ink-muted">中句 1~2句</div>
                    <div className="text-xs font-bold text-ink dark:text-surface-lowest">{activeHumanSpec.mid}</div>
                  </div>
                  <div className="px-1.5 py-1 rounded-sm bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft/60">
                    <div className="text-[9.5px] text-ink-muted">长句 30~40字</div>
                    <div className="text-xs font-bold text-primary dark:text-secondary-bright">{activeHumanSpec.long}</div>
                  </div>
                  <div className="px-1.5 py-1 rounded-sm bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft/60">
                    <div className="text-[9.5px] text-ink-muted">偶发沉默</div>
                    <div className="text-xs font-bold text-ink-secondary">{activeHumanSpec.silent}</div>
                  </div>
                </div>
                <p className="text-[11.5px] text-ink-secondary dark:text-outline-soft leading-snug">
                  {activeHumanSpec.summary}
                </p>
              </div>
            </div>
            <div className="flex items-center justify-between gap-2 pt-2 border-t border-primary/10">
              <button
                type="button"
                onClick={() => void handleSaveHuman()}
                className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
              >
                保存人味策略
              </button>
              <span className="font-mono text-[10px] text-ink-muted">
                即时热生效 · human_policy.json
              </span>
            </div>
          </ChamferCard>
        </div>
      </section>

      <section className="space-y-4">
        <SectionHeader index="02" title="工具箱路由与试跑终端" enCode="TOOLS & DRAW PIPELINE" />
        <ChamferCard crosshair className="p-5 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {tools.map((t) => (
              <div
                key={t.id}
                className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 border-l-[3px] border-l-primary"
              >
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-xs text-ink dark:text-surface-lowest">{t.name}</strong>
                  <span className="font-mono text-[9.5px] font-bold text-primary">{t.scope}</span>
                </div>
                <p className="text-[11px] text-ink-muted mt-1.5 leading-relaxed">{t.desc}</p>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap gap-2">
            <select
              value={toolPick}
              onChange={(e) => setToolPick(e.target.value)}
              className="px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
            >
              {tools.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={toolQuery}
              onChange={(e) => setToolQuery(e.target.value)}
              className="flex-1 min-w-[200px] px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
            />
            <button
              type="button"
              disabled={toolBusy}
              onClick={() => void handleRunTool()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-obsidian text-on-primary dark:bg-primary text-xs font-bold disabled:opacity-60"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{toolBusy ? '试跑中…' : '试跑'}</span>
            </button>
          </div>
          <pre className="p-3.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/30 font-mono text-xs text-ink dark:text-surface-lowest whitespace-pre-wrap">
            {toolOut}
          </pre>
        </ChamferCard>
      </section>

      <section className="space-y-4">
        <SectionHeader index="03" title="真实提示词快照" enCode="REAL PROMPT SNAPSHOT" />
        <ChamferCard className="p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <EditorialTag label={`SNAPSHOT // ${promptScope.toUpperCase()}`} accent="primary" />
            <div className="flex gap-2">
              {(['group', 'dm'] as const).map((sc) => (
                <button
                  key={sc}
                  type="button"
                  onClick={() => setPromptScope(sc)}
                  className={`px-3 py-1 rounded-sm font-mono text-xs font-semibold border ${
                    promptScope === sc
                      ? 'bg-primary text-on-primary border-primary'
                      : 'bg-surface-low dark:bg-obsidian border-outline-soft text-ink-secondary'
                  }`}
                >
                  {sc === 'group' ? '群聊快照' : '私聊快照'}
                </button>
              ))}
            </div>
          </div>
          <pre className="p-4 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/30 font-mono text-[11.5px] text-ink-secondary dark:text-outline-soft whitespace-pre-wrap leading-relaxed max-h-60 overflow-y-auto">
            {promptSnapshot ||
`[SYSTEM // STATIC PREFIX]
身份: ${store.botName} (多模态数字伴随中枢)
模式: ${promptScope === 'group' ? '群聊自然接话' : '私聊直连陪伴'}
文风指纹: ${selectedBook} · 人味档位 ${humanLevel}/5
[DYNAMIC MEMORY ANCHORS]
- 置顶规则 (${store.pinnedMemories.length} 条) 已注入
- 情感影子: ${store.emotionAuthorized ? '受控表达已授权' : '仅观测模式，未覆盖表达'}`}
          </pre>
        </ChamferCard>
      </section>
    </div>
  );
};
