import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, ChevronUp, Plus, Search, Send, Trash2 } from 'lucide-react';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner, SectionHeader } from '../components/SanctumDecor';

export interface PersonaPageProps {
  readonly store: ConsoleStore;
}

export const PersonaPage: React.FC<PersonaPageProps> = ({ store }) => {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [affCollapsed, setAffCollapsed] = useState(false);
  const [affSearch, setAffSearch] = useState('');
  const [soulCollapsed, setSoulCollapsed] = useState(false);
  const [pmSearch, setPmSearch] = useState('');
  const [pmVisibleLimit, setPmVisibleLimit] = useState(60);

  const [mode, setMode] = useState<'whale' | 'generic'>(store.personaMode.mode);
  const [displayName, setDisplayName] = useState(store.personaMode.displayName);
  const [triggers, setTriggers] = useState(store.personaMode.triggers);
  const [replyChars, setReplyChars] = useState(Number(store.controlSettings.reply_chars ?? 60));
  const [replyTokens, setReplyTokens] = useState(Number(store.controlSettings.reply_tokens ?? 180));
  const [bubbles, setBubbles] = useState(Number(store.controlSettings.bubbles ?? 2));
  const [delayMs, setDelayMs] = useState(Number(store.controlSettings.delay_ms ?? 650));

  useEffect(() => {
    setMode(store.personaMode.mode);
    setDisplayName(store.personaMode.displayName);
    setTriggers(store.personaMode.triggers);
  }, [store.personaMode]);

  useEffect(() => {
    if (store.controlSettings.reply_chars != null) setReplyChars(Number(store.controlSettings.reply_chars));
    if (store.controlSettings.reply_tokens != null) setReplyTokens(Number(store.controlSettings.reply_tokens));
    if (store.controlSettings.bubbles != null) setBubbles(Number(store.controlSettings.bubbles));
    if (store.controlSettings.delay_ms != null) setDelayMs(Number(store.controlSettings.delay_ms));
  }, [store.controlSettings]);

  const [afUid, setAfUid] = useState('');
  const [afDelta, setAfDelta] = useState('3');
  const [resetArm, setResetArm] = useState(false);

  const [wishText, setWishText] = useState('');
  const [whisperText, setWhisperText] = useState('');

  const memFields = Object.keys(store.personaMemories);
  const [pmTab, setPmTab] = useState<string>(memFields[0] || '喜欢');
  const [pmNew, setPmNew] = useState('');

  useEffect(() => {
    if (memFields.length > 0 && !memFields.includes(pmTab)) {
      setPmTab(memFields[0]);
    }
  }, [memFields, pmTab]);

  useEffect(() => {
    setPmVisibleLimit(60);
  }, [pmTab, pmSearch]);

  const filteredAffections = useMemo(() => {
    const q = affSearch.trim().toLowerCase();
    if (!q) return store.affections;
    return store.affections.filter(
      (r) =>
        r.nick.toLowerCase().includes(q) ||
        r.uid.toLowerCase().includes(q) ||
        r.memo.toLowerCase().includes(q),
    );
  }, [store.affections, affSearch]);

  const currentTabItems = useMemo(() => {
    const list = store.personaMemories[pmTab] || [];
    const q = pmSearch.trim().toLowerCase();
    return list
      .map((text, idx) => ({ text, idx }))
      .filter((item) => !q || item.text.toLowerCase().includes(q));
  }, [store.personaMemories, pmTab, pmSearch]);

  const handleBumpAffection = () => {
    const uid = afUid.trim();
    const d = Number(afDelta) || 0;
    if (!uid || !d) {
      store.pushToast('请输入有效 QQ 号与分值', 'err');
      return;
    }
    void store.mutateAffection('bump', uid, d);
    setAfUid('');
  };

  const handleAddWish = () => {
    const text = wishText.trim();
    if (!text) return;
    void store.addWish(text);
    setWishText('');
  };

  const handleSendWhisper = () => {
    const text = whisperText.trim();
    if (!text) return;
    void store.sendWhisper(text);
    setWhisperText('');
  };

  const handleAddMemory = () => {
    const val = pmNew.trim();
    if (!val) return;
    void store.mutatePersonaMemory(pmTab, 'add', { text: val });
    setPmNew('');
  };

  return (
    <div className="animate-page-reveal space-y-7">
      <PageBanner
        secCode="SEC-04"
        enTitle="Persona"
        variant="wings"
        title="人格设定与关系档案"
        subtitle="先看她的自我认知与互动关系，再查成长轨迹与生活记忆。设定按需展开，观测不接管表达。"
        right={
          <div className="flex flex-wrap gap-1.5">
            {[
              ['#sec-self', '自我与人设'],
              ['#sec-rel', '好感与愿望墙'],
              ['#sec-mem', '人格记忆与探索'],
            ].map(([href, label]) => (
              <a
                key={href}
                href={href}
                className="px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft font-mono text-[11px] font-semibold text-ink-secondary hover:border-primary hover:text-primary"
              >
                {label}
              </a>
            ))}
          </div>
        }
      />

      {/* 01 Self: Arknights Operator Dossier Split Card */}
      <section id="sec-self" className="space-y-4">
        <SectionHeader index="01" title="自我认知与人设参数" enCode="OPERATOR DOSSIER" />
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
          <div className="lg:col-span-4 relative overflow-hidden rounded-md klein-monolith text-on-primary p-5 shadow-monolith flex flex-col justify-between">
            <svg aria-hidden="true" viewBox="0 0 180 140" fill="none" className="pointer-events-none absolute -right-4 -bottom-2 w-40 h-32 text-on-primary/25">
              <ellipse cx="110" cy="70" rx="68" ry="26" transform="rotate(-18 110 70)" stroke="currentColor" strokeWidth="1" />
              <g transform="translate(62 34) scale(0.7)" stroke="currentColor" strokeWidth="1.2" fill="currentColor" fillOpacity="0.1">
                <path d="M0 32 C18 22, 34 8, 52 0 C44 18, 42 30, 56 38 C76 28, 96 24, 118 28 C94 38, 78 46, 62 52 C42 62, 22 60, 4 50 C14 44, 14 36, 0 32 Z" />
              </g>
            </svg>
            <div className="relative z-10">
              <div className="font-mono text-[10px] tracking-[0.18em] text-on-primary/80">
                PERSONA DOSSIER // 06
              </div>
              <div className="flex items-baseline gap-2.5 mt-2">
                <span className="text-3xl font-bold">{store.botName}</span>
                <span className="font-serif italic text-xl text-on-primary/90">Continuum</span>
              </div>
              <div className="font-mono text-[10.5px] tracking-widest text-on-primary/85 mt-1">
                ✦✦✦✦✦✦ · CONTINUUM
              </div>
            </div>
            <div className="relative z-10 grid grid-cols-2 gap-2 mt-5 pt-3 border-t border-on-primary/20 font-mono text-[10.5px]">
              <div>
                <div className="text-on-primary/70">关系对象</div>
                <div className="text-base font-bold">{store.affections.length} 位</div>
              </div>
              <div>
                <div className="text-on-primary/70">人格记忆</div>
                <div className="text-base font-bold">
                  {Object.values(store.personaMemories).reduce((a, b) => a + b.length, 0)} 条
                </div>
              </div>
            </div>
          </div>

          <ChamferCard crosshair curveAccent className="lg:col-span-8 p-5 flex flex-col justify-between gap-3">
            <label className="block">
              <span className="block font-mono text-[10.5px] font-bold tracking-wider text-ink-muted mb-1.5">
                SELF VIEW · 自我认知核心锚点
              </span>
              <textarea
                rows={3}
                value={store.selfView}
                onChange={(e) => store.setSelfView(e.target.value)}
                className="w-full p-3 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian text-sm text-ink dark:text-surface-lowest focus:outline-none focus:border-primary"
              />
            </label>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => void store.saveSelfView(store.selfView)}
                className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
              >
                保存自我认知
              </button>
              <button
                type="button"
                onClick={() => setSettingsOpen((o) => !o)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/80 dark:bg-obsidian text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary"
              >
                {settingsOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                <span>{settingsOpen ? '收起人设与回复设置' : '展开人设与回复设置'}</span>
              </button>
            </div>
          </ChamferCard>
        </div>

        {settingsOpen ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <ChamferCard className="p-5 space-y-3">
              <EditorialTag label="MODE // PERSONA" accent="primary" />
              <div className="flex gap-3 pt-1">
                {(['whale', 'generic'] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setMode(m)}
                    className={`flex-1 py-2.5 px-3 rounded-sm border text-xs font-bold transition-colors ${
                      mode === m
                        ? 'bg-primary-soft border-primary text-primary'
                        : 'bg-surface-low dark:bg-obsidian border-outline-soft dark:border-outline/40 text-ink-secondary'
                    }`}
                  >
                    {m === 'whale' ? '内置清漪人格' : '通用自定义助手'}
                  </button>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-3 text-xs">
                <label className="block">
                  <span className="font-mono text-[10px] text-ink-muted">显示名称</span>
                  <input
                    type="text"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    className="mt-1 w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest"
                  />
                </label>
                <label className="block">
                  <span className="font-mono text-[10px] text-ink-muted">触发词（逗号分隔）</span>
                  <input
                    type="text"
                    value={triggers}
                    onChange={(e) => setTriggers(e.target.value)}
                    className="mt-1 w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest"
                  />
                </label>
              </div>
              <button
                type="button"
                onClick={() =>
                  void store.savePersonaMode({
                    mode,
                    displayName,
                    triggers,
                    customPersona: store.personaMode.customPersona,
                  })
                }
                className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
              >
                保存人设
              </button>
            </ChamferCard>

            <ChamferCard className="p-5 space-y-3">
              <EditorialTag label="REPLY // RHYTHM" accent="primary" />
              <div className="grid grid-cols-2 gap-3 text-xs">
                <label className="block">
                  <div className="flex justify-between font-mono text-[10.5px] text-ink-muted">
                    <span>单条字数</span><strong className="text-primary">{replyChars}</strong>
                  </div>
                  <input type="range" min={15} max={600} step={5} value={replyChars} onChange={(e) => setReplyChars(Number(e.target.value))} className="w-full mt-1 accent-primary" />
                </label>
                <label className="block">
                  <div className="flex justify-between font-mono text-[10.5px] text-ink-muted">
                    <span>Token 上限</span><strong className="text-primary">{replyTokens}</strong>
                  </div>
                  <input type="range" min={30} max={800} step={10} value={replyTokens} onChange={(e) => setReplyTokens(Number(e.target.value))} className="w-full mt-1 accent-primary" />
                </label>
                <label className="block">
                  <div className="flex justify-between font-mono text-[10.5px] text-ink-muted">
                    <span>气泡条数</span><strong className="text-primary">{bubbles}</strong>
                  </div>
                  <input type="range" min={1} max={3} step={1} value={bubbles} onChange={(e) => setBubbles(Number(e.target.value))} className="w-full mt-1 accent-primary" />
                </label>
                <label className="block">
                  <div className="flex justify-between font-mono text-[10.5px] text-ink-muted">
                    <span>条间延迟</span><strong className="text-primary">{delayMs}ms</strong>
                  </div>
                  <input type="range" min={200} max={5000} step={50} value={delayMs} onChange={(e) => setDelayMs(Number(e.target.value))} className="w-full mt-1 accent-primary" />
                </label>
              </div>
              <button
                type="button"
                onClick={() =>
                  void store.saveControlSettings({
                    reply_chars: replyChars,
                    reply_tokens: replyTokens,
                    bubbles,
                    delay_ms: delayMs,
                  })
                }
                className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
              >
                应用参数
              </button>
            </ChamferCard>
          </div>
        ) : null}
      </section>

      {/* 02 Relations & Wish Wall */}
      <section id="sec-rel" className="space-y-4">
        <SectionHeader index="02" title="互动好感与愿望墙" enCode="RELATIONS & WISHES" />

        <ChamferCard className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
                好感度矩阵 · AFFECTION (-50 ~ +100) · {store.affections.length} 位
              </h3>
              <p className="text-xs text-ink-muted mt-0.5">只影响对话语气温和度，单次限幅 ±5</p>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian">
                <Search className="w-3.5 h-3.5 text-ink-muted" />
                <input
                  type="search"
                  value={affSearch}
                  onChange={(e) => setAffSearch(e.target.value)}
                  placeholder="搜昵称 / QQ…"
                  className="bg-transparent text-xs text-ink dark:text-surface-lowest focus:outline-none w-28"
                />
              </div>
              <Link
                to="/qingyi?pane=shadow"
                className="font-mono text-xs font-semibold text-primary hover:underline"
              >
                查看影子准入 →
              </Link>
              <button
                type="button"
                onClick={() => setAffCollapsed((c) => !c)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary hover:text-primary"
              >
                {affCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
                <span>{affCollapsed ? '展开' : '折叠'}</span>
              </button>
            </div>
          </div>

          {!affCollapsed ? (
            <div className="space-y-2.5 max-h-[340px] overflow-y-auto pr-1">
              {!store.initialLoaded ? (
                <div className="py-8 text-center font-mono text-xs text-ink-muted">正在加载好感度数据…</div>
              ) : filteredAffections.length === 0 ? (
                <div className="py-8 text-center font-mono text-xs text-ink-muted">暂无匹配的好感度记录</div>
              ) : (
                filteredAffections.map((r) => {
                  const barPct = Math.max(4, Math.min(100, Math.round(((r.score + 50) / 150) * 100)));
                  return (
                    <div
                      key={r.uid}
                      className="p-3.5 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-primary/15 dark:border-outline/25 space-y-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="w-7 h-7 rounded-sm bg-primary text-on-primary font-bold text-xs flex items-center justify-center shrink-0">
                            {r.nick.slice(0, 1)}
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <strong className="text-xs text-ink dark:text-surface-lowest">{r.nick}</strong>
                              <span className="font-mono text-[10px] text-ink-muted">{r.uid}</span>
                              <span className="font-mono text-[10px] px-1.5 py-0.5 rounded-sm bg-primary-soft text-primary font-semibold">
                                {r.tier}
                              </span>
                            </div>
                            <div className="text-[11px] text-ink-secondary dark:text-outline-soft mt-0.5 truncate">
                              「{r.memo}」
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center gap-3 font-mono shrink-0">
                          <span className="text-[10.5px] text-ink-muted">{r.lastText}</span>
                          <span className="text-base font-bold text-primary dark:text-secondary-bright">
                            {r.score > 0 ? `+${r.score}` : r.score}
                          </span>
                        </div>
                      </div>
                      <div className="h-1 bg-surface-mid dark:bg-obsidian-soft rounded-sm overflow-hidden">
                        <div
                          className="h-full bg-gradient-to-r from-primary to-secondary-bright"
                          style={{ width: `${barPct}%` }}
                        />
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-outline-soft/70 dark:border-outline/25">
            <input
              type="text"
              value={afUid}
              onChange={(e) => setAfUid(e.target.value)}
              placeholder="QQ 号"
              className="w-36 px-3 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
            />
            <input
              type="number"
              value={afDelta}
              onChange={(e) => setAfDelta(e.target.value)}
              placeholder="±分"
              className="w-20 px-3 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs font-mono text-ink dark:text-surface-lowest"
            />
            <button
              type="button"
              onClick={handleBumpAffection}
              className="px-3.5 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold"
            >
              调整
            </button>
            <button
              type="button"
              onClick={() => setResetArm((a) => !a)}
              className="px-3 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-crimson hover:text-crimson"
            >
              全部归零
            </button>
          </div>
          {resetArm ? (
            <div className="p-3 rounded-sm bg-crimson-soft border border-crimson/30 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-crimson font-semibold">确认将全部关系好感度归零？</span>
              <div className="flex gap-2">
                <button type="button" onClick={() => setResetArm(false)} className="px-3 py-1 rounded-sm bg-surface-lowest border border-outline-soft text-ink">
                  取消
                </button>
                <button
                  type="button"
                  onClick={() => {
                    void store.mutateAffection('reset');
                    setResetArm(false);
                  }}
                  className="px-3 py-1 rounded-sm bg-crimson text-on-primary font-bold"
                >
                  确认归零
                </button>
              </div>
            </div>
          ) : null}
        </ChamferCard>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <ChamferCard className="p-5 flex flex-col justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-3">
                愿望墙 · WISH WALL
              </h3>
              <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
                {store.wishes.map((w) => (
                  <div
                    key={w.id}
                    className="p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 text-xs"
                  >
                    <div className="font-mono text-[10px] text-ink-muted mb-1">{w.time}</div>
                    <div className="text-ink dark:text-surface-lowest font-medium">{w.text}</div>
                    {w.reply ? (
                      <div className="mt-2 pl-2.5 border-l-2 border-primary text-ink-secondary dark:text-outline-soft">
                        {w.reply}
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                value={wishText}
                onChange={(e) => setWishText(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleAddWish()}
                placeholder="替她写一条愿望…"
                className="flex-1 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
              />
              <button
                type="button"
                onClick={handleAddWish}
                className="inline-flex items-center gap-1 px-3.5 py-2 rounded-sm bg-obsidian text-on-primary dark:bg-primary text-xs font-bold"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>添加</span>
              </button>
            </div>
          </ChamferCard>

          <ChamferCard className="p-5 flex flex-col justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-3">
                控制台悄悄话 · DIRECT WHISPER
              </h3>
              <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
                {store.whispers.map((m) => (
                  <div
                    key={m.id}
                    className={`flex flex-col ${m.side === 'user' ? 'items-end' : 'items-start'}`}
                  >
                    <div
                      className={`max-w-[85%] px-3.5 py-2 rounded-md text-xs leading-relaxed ${
                        m.side === 'user'
                          ? 'bg-primary text-on-primary'
                          : 'bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/30 text-ink dark:text-surface-lowest'
                      }`}
                    >
                      <div className="font-mono text-[9.5px] opacity-75 mb-0.5">
                        {m.who} · {m.time}
                      </div>
                      {m.text}
                    </div>
                  </div>
                ))}
              </div>
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                value={whisperText}
                onChange={(e) => setWhisperText(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSendWhisper()}
                placeholder="跟她说点悄悄话…"
                className="flex-1 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
              />
              <button
                type="button"
                onClick={handleSendWhisper}
                className="inline-flex items-center gap-1 px-3.5 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
              >
                <Send className="w-3.5 h-3.5" />
                <span>发送</span>
              </button>
            </div>
          </ChamferCard>
        </div>
      </section>

      {/* 03 Soul Memory & Exploring (Fixed Height + Scroll + Search + Collapse) */}
      <section id="sec-mem" className="space-y-4">
        <SectionHeader
          index="03"
          title="人格记忆与自主探索"
          enCode="SOUL EDITOR"
          right={
            <button
              type="button"
              onClick={() => setSoulCollapsed((c) => !c)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-primary/20 dark:border-outline/40 sanctum-glass text-xs font-semibold text-ink-secondary hover:border-primary hover:text-primary"
            >
              {soulCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
              <span>{soulCollapsed ? '展开人格记忆' : '折叠面板'}</span>
            </button>
          }
        />
        {!soulCollapsed ? (
          <ChamferCard className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {memFields.map((field) => (
                  <button
                    key={field}
                    type="button"
                    onClick={() => setPmTab(field)}
                    className={`px-3 py-1 rounded-sm font-mono text-xs font-semibold border transition-colors ${
                      pmTab === field
                        ? 'bg-primary text-on-primary border-primary'
                        : 'bg-surface-low dark:bg-obsidian border-outline-soft dark:border-outline/40 text-ink-secondary'
                    }`}
                  >
                    {field} ({(store.personaMemories[field] || []).length})
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian">
                <Search className="w-3.5 h-3.5 text-ink-muted shrink-0" />
                <input
                  type="search"
                  value={pmSearch}
                  onChange={(e) => setPmSearch(e.target.value)}
                  placeholder={`在「${pmTab}」中检索…`}
                  className="bg-transparent text-xs text-ink dark:text-surface-lowest focus:outline-none w-40"
                />
              </div>
            </div>

            <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
              {!store.initialLoaded ? (
                <div className="py-10 text-center font-mono text-xs text-ink-muted">正在加载人格记忆库…</div>
              ) : currentTabItems.length === 0 ? (
                <div className="py-10 text-center font-mono text-xs text-ink-muted">当前分类暂无匹配记忆</div>
              ) : (
                <>
                  {currentTabItems.slice(0, pmVisibleLimit).map((item) => (
                    <div
                      key={`${pmTab}-${item.idx}`}
                      className="flex items-center justify-between gap-3 px-3 py-2 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 text-xs"
                    >
                      <span className="text-ink dark:text-surface-lowest break-words min-w-0">
                        <span className="font-mono text-[10px] text-ink-muted mr-2">#{item.idx + 1}</span>
                        {item.text}
                      </span>
                      <button
                        type="button"
                        onClick={() => void store.mutatePersonaMemory(pmTab, 'remove', { index: item.idx })}
                        className="text-ink-muted hover:text-crimson shrink-0"
                        aria-label="删除记忆条"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                  {currentTabItems.length > pmVisibleLimit ? (
                    <div className="pt-2 text-center">
                      <button
                        type="button"
                        onClick={() => setPmVisibleLimit((n) => n + 80)}
                        className="px-4 py-1.5 rounded-sm border border-primary/25 bg-primary-soft/60 text-primary font-mono text-xs font-semibold hover:bg-primary hover:text-on-primary transition-colors"
                      >
                        加载更多（当前已显 {pmVisibleLimit} / 共 {currentTabItems.length} 条）
                      </button>
                    </div>
                  ) : null}
                </>
              )}
            </div>

            <div className="flex gap-2 pt-2 border-t border-outline-soft/70 dark:border-outline/25">
              <input
                type="text"
                value={pmNew}
                onChange={(e) => setPmNew(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleAddMemory()}
                placeholder={`为「${pmTab}」写入一条新记忆…`}
                className="flex-1 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
              />
              <button
                type="button"
                onClick={handleAddMemory}
                className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
              >
                添加
              </button>
            </div>
          </ChamferCard>
        ) : null}
      </section>
    </div>
  );
};
