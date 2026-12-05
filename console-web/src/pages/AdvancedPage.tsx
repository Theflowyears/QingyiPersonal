import React, { useEffect, useState } from 'react';
import { RefreshCw, Save } from 'lucide-react';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';

export interface AdvancedPageProps {
  readonly store: ConsoleStore;
}

export const AdvancedPage: React.FC<AdvancedPageProps> = ({ store }) => {
  const [cfg, setCfg] = useState({
    cool: 12,
    every: 6,
    prob: 0.8,
    force: 8,
    debounce: 2.0,
    minHuman: 1,
    patrolInterval: 100,
    maxGroups: 20,
    ctxCount: 12,
    biliMax: 5,
    biliGap: 2,
    curMax: 5,
    shareMax: 1,
    shareGap: 6,
    replyChars: 60,
    replyTokens: 180,
    bubbles: 2,
    delayMs: 650,
    reportChars: 200,
    reportMax: 300,
  });

  useEffect(() => {
    const s = store.controlSettings;
    if (!s || Object.keys(s).length === 0) return;
    setCfg((prev) => ({
      cool: Number(s.GROUP_AUTO_REPLY_COOLDOWN ?? prev.cool),
      every: Number(s.GROUP_AUTO_REPLY_EVERY ?? prev.every),
      prob: Number(s.GROUP_AUTO_REPLY_PROB ?? prev.prob),
      force: Number(s.GROUP_AUTO_REPLY_FORCE ?? prev.force),
      debounce: Number(s.GROUP_AUTO_REPLY_DEBOUNCE ?? prev.debounce),
      minHuman: Number(s.GROUP_AUTO_REPLY_MIN_HUMAN ?? prev.minHuman),
      patrolInterval: Number(s.PERIODIC_REVIEW_INTERVAL_SECONDS ?? prev.patrolInterval),
      maxGroups: Number(s.MAX_GROUPS_PER_REVIEW ?? prev.maxGroups),
      ctxCount: Number(s.ACTIVE_GROUP_CONTEXT_LIMIT ?? prev.ctxCount),
      biliMax: Number(s.BILI_AUTO_MAX_PER_DAY ?? prev.biliMax),
      biliGap: Number(s.BILI_AUTO_MIN_GAP_HOURS ?? prev.biliGap),
      curMax: Number(s.CURIOSITY_MAX_PER_DAY ?? prev.curMax),
      shareMax: Number(s.CURIOSITY_SHARE_MAX_PER_DAY ?? prev.shareMax),
      shareGap: Number(s.CURIOSITY_SHARE_MIN_INTERVAL_HOURS ?? prev.shareGap),
      replyChars: Number(s.reply_chars ?? prev.replyChars),
      replyTokens: Number(s.reply_tokens ?? prev.replyTokens),
      bubbles: Number(s.bubbles ?? prev.bubbles),
      delayMs: Number(s.delay_ms ?? prev.delayMs),
      reportChars: Number(s.reply_chars_report ?? prev.reportChars),
      reportMax: Number(s.report_max_chars ?? prev.reportMax),
    }));
  }, [store.controlSettings]);

  const handleSave = () => {
    void store.saveControlSettings({
      GROUP_AUTO_REPLY_COOLDOWN: cfg.cool,
      GROUP_AUTO_REPLY_EVERY: cfg.every,
      GROUP_AUTO_REPLY_PROB: cfg.prob,
      GROUP_AUTO_REPLY_FORCE: cfg.force,
      GROUP_AUTO_REPLY_DEBOUNCE: cfg.debounce,
      GROUP_AUTO_REPLY_MIN_HUMAN: cfg.minHuman,
      PERIODIC_REVIEW_INTERVAL_SECONDS: cfg.patrolInterval,
      MAX_GROUPS_PER_REVIEW: cfg.maxGroups,
      ACTIVE_GROUP_CONTEXT_LIMIT: cfg.ctxCount,
      BILI_AUTO_MAX_PER_DAY: cfg.biliMax,
      BILI_AUTO_MIN_GAP_HOURS: cfg.biliGap,
      CURIOSITY_MAX_PER_DAY: cfg.curMax,
      CURIOSITY_SHARE_MAX_PER_DAY: cfg.shareMax,
      CURIOSITY_SHARE_MIN_INTERVAL_HOURS: cfg.shareGap,
      reply_chars: cfg.replyChars,
      reply_tokens: cfg.replyTokens,
      bubbles: cfg.bubbles,
      delay_ms: cfg.delayMs,
      reply_chars_report: cfg.reportChars,
      report_max_chars: cfg.reportMax,
    });
  };

  const field = (label: string, unit: string, key: keyof typeof cfg, step = 1) => (
    <label
      key={key}
      className="flex items-center justify-between gap-3 py-2 border-b border-primary/10 dark:border-outline/20 last:border-b-0 text-xs"
    >
      <span className="text-ink-secondary dark:text-outline-soft font-medium">{label}</span>
      <span className="inline-flex items-center gap-1.5 shrink-0">
        <input
          type="number"
          step={step}
          value={cfg[key]}
          onChange={(e) => setCfg({ ...cfg, [key]: Number(e.target.value) })}
          className="w-24 px-2.5 py-1.5 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian font-mono text-xs text-right text-ink dark:text-surface-lowest focus:outline-none focus:border-primary"
        />
        <span className="font-mono text-[10px] text-ink-muted w-9">{unit}</span>
      </span>
    </label>
  );

  return (
    <div className="animate-page-reveal space-y-6 pb-16">
      <PageBanner
        secCode="SEC-09"
        enTitle="Hot Tuning"
        variant="pulse"
        title="高级设置与热加载调优中心"
        subtitle="保存后由控制层经 inbox 异步下发，运行进程最长 2 秒接管，全程无需重启机器人。"
      />

      {/* Symmetric 2x2 Equal-Height Matrix — Zero Layout Misalignment */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-stretch">
        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <EditorialTag label="01 // REPLY RHYTHM" accent="primary" />
              <span className="font-mono text-[10px] text-ink-muted">6 PARAMS</span>
            </div>
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-2">
              水群说话节奏控制
            </h3>
            {field('接话冷却时间', 'SEC', 'cool')}
            {field('每 N 条考虑接话', 'MSG', 'every')}
            {field('满足条件接话概率', '0~1', 'prob', 0.05)}
            {field('连续沉默强制发言', 'MSG', 'force')}
            {field('消息防抖缓冲延迟', 'SEC', 'debounce', 0.5)}
            {field('最少真人发言门槛', 'MSG', 'minHuman')}
          </div>
        </ChamferCard>

        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <EditorialTag label="02 // LENGTH & REPORT" accent="primary" />
              <span className="font-mono text-[10px] text-ink-muted">6 PARAMS</span>
            </div>
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-2">
              回复长度与办事汇报限额
            </h3>
            {field('水群单条字数上限', 'CHR', 'replyChars', 5)}
            {field('水群生成 Token 上限', 'TOK', 'replyTokens', 10)}
            {field('单次拆分气泡条数', 'BUB', 'bubbles')}
            {field('气泡间自然停顿', 'MS', 'delayMs', 50)}
            {field('办事汇报单条上限', 'CHR', 'reportChars', 10)}
            {field('办事汇报总字数硬顶', 'CHR', 'reportMax', 10)}
          </div>
        </ChamferCard>

        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <EditorialTag label="03 // PATROL & CTX" accent="emerald" />
              <span className="font-mono text-[10px] text-ink-muted">3 PARAMS</span>
            </div>
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-2">
              定时巡群与上下文窗口
            </h3>
            {field('巡群检查周期', 'SEC', 'patrolInterval', 10)}
            {field('每轮最多扫描群数', 'GRP', 'maxGroups')}
            {field('群聊上下文注入条数', 'MSG', 'ctxCount')}
          </div>
          <div className="mt-4 p-3 rounded-sm bg-primary-soft/65 dark:bg-primary/15 text-[11px] text-ink-secondary dark:text-outline-soft">
            巡群只检查新消息，无新动态不触发模型调用，几乎零额外开销。
          </div>
        </ChamferCard>

        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <EditorialTag label="04 // AUTONOMY QUOTA" accent="crimson" />
              <span className="font-mono text-[10px] text-ink-muted">5 PARAMS</span>
            </div>
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest mb-2">
              自主探索与主动分享预算
            </h3>
            {field('每日自主刷 B 站上限', 'VID', 'biliMax')}
            {field('刷视频最小冷却间隔', 'HRS', 'biliGap', 0.5)}
            {field('每日自主查资料次数', 'RUN', 'curMax')}
            {field('每日主动私聊分享上限', 'MSG', 'shareMax')}
            {field('主动分享冷却间隔', 'HRS', 'shareGap')}
          </div>
        </ChamferCard>
      </div>

      {/* Sticky Action Bar */}
      <div className="sticky bottom-20 lg:bottom-4 z-30 flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 rounded-md sanctum-glass border border-primary/35 shadow-sanctum-lg">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={handleSave}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
          >
            <Save className="w-3.5 h-3.5" />
            <span>保存并生效</span>
          </button>
          <button
            type="button"
            onClick={() => {
              void store.hydrateProductionData(true);
              store.pushToast('已重新同步运行进程当前配置', 'ok');
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-primary/25 dark:border-outline/40 text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>重新读取</span>
          </button>
        </div>
        <span className="font-mono text-[11px] text-primary dark:text-secondary-bright font-semibold">
          INBOX HOT-RELOAD · ZERO RESTART
        </span>
      </div>
    </div>
  );
};
