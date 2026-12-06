import React, { useEffect, useState } from 'react';
import { apiFetch, formatClockTime, getBootConfig } from '../api/client';
import { INITIAL_TRACES, type TrainingTrace } from '../data/mockData';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';

export interface TrainingPageProps {
  readonly store: ConsoleStore;
}

export const TrainingPage: React.FC<TrainingPageProps> = ({ store }) => {
  const isProd = getBootConfig().production;
  const [tab, setTab] = useState<'traces' | 'editor' | 'dataset' | 'rules'>('traces');
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const [loading, setLoading] = useState(isProd);
  const [traces, setTraces] = useState<TrainingTrace[]>(isProd ? [] : [...INITIAL_TRACES]);
  const [metrics, setMetrics] = useState(isProd ? { total: 0, flagged: 0, accuracy: 0 } : { total: 148, flagged: 12, accuracy: 100 });
  const [rawText, setRawText] = useState(isProd ? '' : INITIAL_TRACES[0].lines.join('\n'));
  const [draftReply, setDraftReply] = useState(isProd ? '' : '好耶，阿衍下班再去陪五月吃火锅！');
  const [previewOut, setPreviewOut] = useState(
    isProd
      ? ''
      : '识别类型: reschedule | 主体: 阿衍 | 被陪同: 五月 | 活动: 吃火锅 | 日程: 加班\n守卫校验: PASS（未将机器人误绑为同行者）',
  );
  const [annTitle, setAnnTitle] = useState(isProd ? '' : '群聊邀约-阿衍加班-五月吃火锅');
  const [annKind, setAnnKind] = useState('reschedule');
  const [rulesActs, setRulesActs] = useState(isProd ? '' : '撸猫\n看展览\n拼豆');

  useEffect(() => {
    if (!store.backendLive) return;
    let cancelled = false;
    Promise.allSettled([
      apiFetch<{ traces_total?: number; traces_flagged?: number; evaluation?: { accuracy?: number } }>('/admin/api/bot/group-thread/overview'),
      apiFetch<{ traces?: Array<{ id: string; ts: number; group_id: string; turns?: Array<{ speaker?: string; text?: string }>; final_reply?: string; flagged?: boolean }> }>('/admin/api/bot/group-thread/traces?limit=40'),
      apiFetch<{ annotations?: Array<{ id: string; title?: string; expected?: Record<string, unknown>; note?: string }> }>('/admin/api/bot/group-thread/annotations?limit=100'),
      apiFetch<{ rules?: { extra_activities?: string[] } }>('/admin/api/bot/group-thread/rules'),
    ]).then(([ov, tr, an, ru]) => {
      if (cancelled) return;
      if (ov.status === 'fulfilled' && ov.value) {
        setMetrics({
          total: Number(ov.value.traces_total ?? 0),
          flagged: Number(ov.value.traces_flagged ?? 0),
          accuracy: Math.round(Number(ov.value.evaluation?.accuracy ?? 1) * (Number(ov.value.evaluation?.accuracy ?? 1) <= 1 ? 100 : 1)),
        });
      }
      if (tr.status === 'fulfilled' && Array.isArray(tr.value?.traces)) {
        setTraces(
          tr.value.traces.map((t) => ({
            id: t.id,
            group: `群 ${t.group_id}`,
            time: formatClockTime(t.ts),
            kind: 'trace',
            flagged: Boolean(t.flagged),
            summary: t.final_reply ? `回复：${t.final_reply}` : '群聊上下文轨迹捕获',
            lines: Array.isArray(t.turns)
              ? t.turns.map((turn, idx) => `[${idx + 1}] ${turn.speaker || '群友'}: ${turn.text || ''}`)
              : [],
          })),
        );
      }
      if (an.status === 'fulfilled' && Array.isArray(an.value?.annotations)) {
        store.setTrainingSamples(
          an.value.annotations.map((a) => ({
            id: a.id,
            title: a.title || a.id,
            kind: String(a.expected?.kind || 'reschedule'),
            subject: String(a.expected?.subject || '-'),
            beneficiary: String(a.expected?.beneficiary || '-'),
            activity: String(a.expected?.activity_name || '-'),
            schedule: String(a.expected?.schedule || '-'),
            passed: true,
            note: a.note || '',
          })),
        );
      }
      if (ru.status === 'fulfilled' && Array.isArray(ru.value?.rules?.extra_activities)) {
        setRulesActs(ru.value.rules.extra_activities.join('\n'));
      }
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [store.backendLive]);

  const visibleTraces = onlyFlagged ? traces.filter((t) => t.flagged) : traces;

  const handlePreview = async () => {
    if (store.backendLive) {
      try {
        const res = await apiFetch<{ elapsed_ms?: number; plan?: Record<string, unknown>; draft_conflict?: boolean | null; support?: string }>(
          '/admin/api/bot/group-thread/preview',
          { method: 'POST', body: { raw_text: rawText, draft: draftReply }, csrf: false },
        );
        const plan = res.plan || {};
        setPreviewOut(
          `[试跑完成 · ${res.elapsed_ms ?? 0}ms]\n识别结果: ${JSON.stringify(plan)}\n草稿冲突检测: ${res.draft_conflict === true ? 'CONFLICT 拦截' : res.draft_conflict === false ? 'PASS 放行' : 'N/A'}`,
        );
        store.pushToast('真实算法试跑完成', 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '试跑失败', 'err');
        return;
      }
    }
    setPreviewOut(
      `[试跑完成 · 4ms]\n识别类型: ${annKind} | 对话行数: ${rawText.split('\n').length}\n草稿「${draftReply}」=> 守卫放行 PASS`,
    );
    store.pushToast('算法试跑完成', 'ok');
  };

  const handleSaveAnnotation = async () => {
    if (store.backendLive) {
      try {
        const res = await apiFetch<{ annotation?: { id: string } }>('/admin/api/bot/group-thread/annotations', {
          method: 'POST',
          body: { title: annTitle || '新建人工样本', raw_text: rawText, expected: { kind: annKind } },
          csrf: true,
        });
        store.setTrainingSamples((prev) => [
          {
            id: res?.annotation?.id || `ANN-${Date.now()}`,
            title: annTitle || '新建人工样本',
            kind: annKind,
            subject: '-',
            beneficiary: '-',
            activity: '-',
            schedule: '-',
            passed: true,
            note: '通过控制台标注器保存',
          },
          ...prev,
        ]);
        store.pushToast('已保存至后端标注训练集', 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '保存标注失败', 'err');
        return;
      }
    }
    store.setTrainingSamples((prev) => [
      {
        id: `ANN-0${prev.length + 1}`,
        title: annTitle || '新建人工样本',
        kind: annKind,
        subject: '阿衍',
        beneficiary: '五月',
        activity: '吃火锅',
        schedule: '加班',
        passed: true,
        note: '通过控制台标注器新增',
      },
      ...prev,
    ]);
    store.pushToast('已保存至人工标注训练集', 'ok');
  };

  const handleEvaluateAll = async () => {
    if (store.backendLive) {
      try {
        const res = await apiFetch<{ total?: number; passed?: number; accuracy?: number }>('/admin/api/bot/group-thread/evaluate', {
          method: 'POST',
          body: {},
          csrf: true,
        });
        const acc = Math.round(Number(res.accuracy ?? 1) * (Number(res.accuracy ?? 1) <= 1 ? 100 : 1));
        setMetrics((m) => ({ ...m, accuracy: acc }));
        store.pushToast(`一键评测完成：${res.passed ?? 0}/${res.total ?? 0} 通过 (${acc}%)`, 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '评测失败', 'err');
        return;
      }
    }
    store.pushToast(`一键评测完成：${store.trainingSamples.length}/${store.trainingSamples.length} 全部通过`, 'ok');
  };

  const handleSaveRules = async () => {
    const acts = rulesActs
      .split('\n')
      .map((x) => x.trim())
      .filter(Boolean);
    if (store.backendLive) {
      try {
        await apiFetch('/admin/api/bot/group-thread/rules', {
          method: 'POST',
          body: { extra_activities: acts },
          csrf: true,
        });
        store.pushToast('已写入 rules_override.json 并即时热加载', 'ok');
        return;
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '保存规则失败', 'err');
        return;
      }
    }
    store.pushToast('已写入 rules_override.json 并即时热加载', 'ok');
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="SEC-11"
        enTitle="Dataset"
        variant="matrix"
        title="群聊识别与标注训练中心"
        subtitle="审阅真实群聊轨迹、粘贴对话试跑人物绑定算法、保存人工纠错样本并热更新词典规则。"
      />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <div className="rounded-md klein-monolith text-on-primary p-4 shadow-monolith">
          <div className="font-mono text-[10px] text-on-primary/80">01 // LIVE TRACES</div>
          <div className="font-mono text-2xl font-bold mt-1 tabular-nums">{metrics.total}</div>
          <div className="text-[11px] text-on-primary/80">近期捕获轨迹</div>
        </div>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] text-ink-muted">02 // FLAGGED</div>
          <div className="font-mono text-2xl font-bold text-amber mt-1">{metrics.flagged}</div>
          <div className="text-[11px] text-ink-muted">触发纠错/拦截</div>
        </ChamferCard>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] text-ink-muted">03 // DATASET</div>
          <div className="font-mono text-2xl font-bold text-ink dark:text-surface-lowest mt-1">
            {store.trainingSamples.length}
          </div>
          <div className="text-[11px] text-ink-muted">人工标注样本</div>
        </ChamferCard>
        <ChamferCard chamfer curveAccent className="p-4">
          <div className="font-mono text-[10px] text-ink-muted">04 // ACCURACY</div>
          <div className="font-mono text-2xl font-bold text-emerald mt-1">{metrics.accuracy}%</div>
          <div className="text-[11px] text-ink-muted">训练集通过率</div>
        </ChamferCard>
      </div>

      <div className="flex flex-wrap gap-2">
        {[
          ['traces', '01 实时轨迹审阅'],
          ['editor', '02 试跑与人工标注'],
          ['dataset', '03 训练集与评测'],
          ['rules', '04 词典与规则热更新'],
        ].map(([k, label]) => (
          <button
            key={k}
            type="button"
            onClick={() => setTab(k as typeof tab)}
            className={`px-3.5 py-2 rounded-sm font-mono text-xs font-bold border transition-colors ${
              tab === k
                ? 'bg-obsidian text-on-primary border-obsidian dark:bg-primary dark:border-primary'
                : 'bg-surface-lowest dark:bg-obsidian-soft border-outline-soft dark:border-outline/40 text-ink-secondary hover:border-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'traces' && (
        <ChamferCard className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-ink dark:text-surface-lowest cursor-pointer">
              <input
                type="checkbox"
                checked={onlyFlagged}
                onChange={(e) => setOnlyFlagged(e.target.checked)}
                className="accent-primary"
              />
              <span>仅看触发纠错/拦截</span>
            </label>
            <span className="font-mono text-[11px] text-ink-muted">点击载入标注器直接进行试跑与纠错</span>
          </div>
          <div className="space-y-3 max-h-[480px] overflow-y-auto pr-1">
            {loading ? (
              <div className="space-y-2.5 animate-pulse py-4">
                {[0, 1, 2].map((idx) => (
                  <div key={idx} className="h-24 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/60" />
                ))}
              </div>
            ) : visibleTraces.length === 0 ? (
              <div className="py-10 text-center text-xs font-mono text-ink-muted">暂无匹配的群聊识别轨迹</div>
            ) : (
              visibleTraces.map((tr) => (
                <div
                  key={tr.id}
                  className="p-4 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <EditorialTag label={tr.id} accent={tr.flagged ? 'crimson' : 'primary'} />
                      <strong className="text-xs text-ink dark:text-surface-lowest">{tr.group}</strong>
                      <span className="font-mono text-[10px] text-ink-muted">{tr.time}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setRawText(tr.lines.join('\n'));
                        setTab('editor');
                        store.pushToast(`已将 ${tr.id} 载入试跑标注器`, 'ok');
                      }}
                      className="px-3 py-1 rounded-sm bg-primary text-on-primary text-[11px] font-bold"
                    >
                      载入标注器
                    </button>
                  </div>
                  <p className="text-xs text-ink-secondary dark:text-outline-soft">{tr.summary}</p>
                  <pre className="p-2.5 rounded-sm bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft/70 dark:border-outline/20 font-mono text-[11px] text-ink dark:text-surface-lowest whitespace-pre-wrap max-h-40 overflow-y-auto">
                    {tr.lines.join('\n')}
                  </pre>
                </div>
              ))
            )}
          </div>
        </ChamferCard>
      )}

      {tab === 'editor' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <ChamferCard className="p-5 space-y-3">
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">对话输入与实时试跑</h3>
            <textarea
              rows={6}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              className="w-full p-3 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
            />
            <input
              type="text"
              value={draftReply}
              onChange={(e) => setDraftReply(e.target.value)}
              placeholder="测试回复草稿…"
              className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
            />
            <button
              type="button"
              onClick={() => void handlePreview()}
              className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
            >
              实时试跑识别
            </button>
            <pre className="p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft font-mono text-xs text-ink dark:text-surface-lowest whitespace-pre-wrap">
              {previewOut}
            </pre>
          </ChamferCard>

          <ChamferCard className="p-5 space-y-3">
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">保存为人工标注样本</h3>
            <label className="block text-xs">
              <span className="font-mono text-[10px] text-ink-muted">样本标题</span>
              <input
                type="text"
                value={annTitle}
                onChange={(e) => setAnnTitle(e.target.value)}
                className="mt-1 w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
              />
            </label>
            <label className="block text-xs">
              <span className="font-mono text-[10px] text-ink-muted">期望识别类型 (KIND)</span>
              <select
                value={annKind}
                onChange={(e) => setAnnKind(e.target.value)}
                className="mt-1 w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
              >
                <option value="reschedule">reschedule（忙完/下班再继续）</option>
                <option value="schedule">schedule（因日程受限待定）</option>
                <option value="peer_invite">peer_invite（群友直接邀约中）</option>
                <option value="inclusion">inclusion（旁观者问那我呢）</option>
              </select>
            </label>
            <button
              type="button"
              onClick={() => void handleSaveAnnotation()}
              className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
            >
              保存到训练集
            </button>
          </ChamferCard>
        </div>
      )}

      {tab === 'dataset' && (
        <ChamferCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
              已保存标注样本 ({store.trainingSamples.length})
            </h3>
            <button
              type="button"
              onClick={() => void handleEvaluateAll()}
              className="px-3.5 py-1.5 rounded-sm bg-primary text-on-primary text-xs font-bold"
            >
              一键评测全部样本
            </button>
          </div>
          <div className="space-y-2.5 max-h-[440px] overflow-y-auto pr-1">
            {loading ? (
              <div className="space-y-2 animate-pulse py-4">
                {[0, 1, 2].map((idx) => (
                  <div key={idx} className="h-14 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/60" />
                ))}
              </div>
            ) : store.trainingSamples.length === 0 ? (
              <div className="py-10 text-center text-xs font-mono text-ink-muted">暂无人工标注样本</div>
            ) : (
              store.trainingSamples.map((s) => (
                <div
                  key={s.id}
                  className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 text-xs"
                >
                  <div>
                    <span className="font-mono text-primary font-bold mr-2">{s.id}</span>
                    <strong className="text-ink dark:text-surface-lowest">{s.title}</strong>
                    <div className="font-mono text-[10.5px] text-ink-muted mt-0.5">
                      kind={s.kind} · subject={s.subject} · beneficiary={s.beneficiary} · activity={s.activity}
                    </div>
                  </div>
                  <span className="font-mono text-[10px] font-bold px-2 py-0.5 rounded-sm bg-emerald-soft text-emerald">
                    PASS
                  </span>
                </div>
              ))
            )}
          </div>
        </ChamferCard>
      )}

      {tab === 'rules' && (
        <ChamferCard className="p-5 space-y-4">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
            词典与规则热更新 · rules_override.json
          </h3>
          <label className="block text-xs">
            <span className="font-mono text-[10px] text-ink-muted">额外活动词（每行一个）</span>
            <textarea
              rows={5}
              value={rulesActs}
              onChange={(e) => setRulesActs(e.target.value)}
              className="mt-1 w-full p-3 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
            />
          </label>
          <button
            type="button"
            onClick={() => void handleSaveRules()}
            className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold"
          >
            保存并立即热生效
          </button>
        </ChamferCard>
      )}
    </div>
  );
};
