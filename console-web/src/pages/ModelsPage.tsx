import React, { useEffect, useState } from 'react';
import { ROUTE_CHAINS, type ModelRoleDef } from '../data/mockData';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';

export interface ModelsPageProps {
  readonly store: ConsoleStore;
}

export const ModelsPage: React.FC<ModelsPageProps> = ({ store }) => {
  const [activeRole, setActiveRole] = useState<string>('text');
  const emptyRole: ModelRoleDef = {
    role: 'text',
    label: '正在加载…',
    model: '',
    baseUrl: '',
    configured: false,
    maxTokens: 2048,
    timeout: 60,
    effort: '',
    purpose: '正在读取后端模型配置…',
    providerLabel: '',
  };
  const current = store.models.find((m) => m.role === activeRole) || store.models[0] || emptyRole;
  const [draft, setDraft] = useState<ModelRoleDef>(current);
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [asrChance, setAsrChance] = useState(store.asrChance);

  useEffect(() => {
    const matched = store.models.find((m) => m.role === activeRole) || store.models[0];
    if (matched) setDraft(matched);
  }, [store.models, activeRole]);

  useEffect(() => {
    setAsrChance(store.asrChance);
  }, [store.asrChance]);

  const selectRole = (m: ModelRoleDef) => {
    setActiveRole(m.role);
    setDraft(m);
    setApiKeyInput('');
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="SEC-07"
        enTitle="Neural Matrix"
        variant="matrix"
        title="模型矩阵与降级路由配置"
        subtitle="先配文本首选模型即可正常聊天；视觉、视频理解、长文、生图与语音通道按需启用并支持自动降级。"
      />

      <details className="bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft dark:border-outline/30 rounded-md p-4 text-xs shadow-sanctum">
        <summary className="cursor-pointer font-bold text-ink dark:text-surface-lowest">
          首次配置 API 指南：接口地址、模型 ID 与 API 密钥从哪获取？
        </summary>
        <p className="text-ink-secondary dark:text-outline-soft mt-2 leading-relaxed">
          文本、视觉、视频和长文模型均兼容标准 OpenAI `/v1` 地址；已有密钥在同一接口下可留空沿用。
        </p>
      </details>

      {/* 10-Role Matrix */}
      <ChamferCard crosshair className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
            十角色模型矩阵 · MODEL MATRIX
          </h3>
          <span className="font-mono text-[11px] text-primary dark:text-secondary-bright font-semibold">
            当前对话首选：{store.adaptSummary}
          </span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
          {store.models.map((m) => {
            const on = m.role === activeRole;
            return (
              <button
                key={m.role}
                type="button"
                onClick={() => selectRole(m)}
                className={`text-left p-3.5 rounded-sm border chamfer-sm transition-all ${
                  on
                    ? 'bg-primary text-on-primary border-primary shadow-monolith'
                    : 'bg-surface-low/80 dark:bg-obsidian border-outline-soft/80 dark:border-outline/30 hover:border-primary'
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <span className={`text-xs font-bold truncate ${on ? 'text-on-primary' : 'text-ink dark:text-surface-lowest'}`}>
                    {m.label}
                  </span>
                  <span
                    className={`font-mono text-[9.5px] font-bold px-1.5 py-0.5 rounded-sm shrink-0 ${
                      on
                        ? 'bg-on-primary/20 text-on-primary'
                        : m.configured
                        ? 'bg-emerald-soft text-emerald'
                        : 'bg-amber-soft text-amber'
                    }`}
                  >
                    {m.configured ? '就绪' : '未配'}
                  </span>
                </div>
                <div className={`font-mono text-[11px] truncate ${on ? 'text-on-primary/90' : 'text-ink-secondary dark:text-outline-soft'}`}>
                  {m.model}
                </div>
                <div className={`font-mono text-[9.5px] mt-1.5 ${on ? 'text-on-primary/75' : 'text-ink-muted'}`}>
                  {m.providerLabel} · {m.role.toUpperCase()}
                </div>
              </button>
            );
          })}
        </div>
      </ChamferCard>

      {/* Edit + Advanced (Strictly Equal Height items-stretch) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-stretch">
        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between gap-4">
          <div className="space-y-3.5">
            <div className="flex items-center justify-between gap-2">
              <EditorialTag label={`EDIT // ${draft.role.toUpperCase()}`} accent="primary" />
              {draft.role === 'text' ? (
                <button
                  type="button"
                  onClick={() =>
                    setDraft({
                      ...draft,
                      model: 'deepseek-chat',
                      baseUrl: 'https://api.deepseek.com/v1',
                      providerLabel: 'DeepSeek',
                    })
                  }
                  className="font-mono text-[10.5px] font-semibold px-2.5 py-1 rounded-sm border border-primary/25 hover:border-primary text-primary bg-primary-soft/50"
                >
                  填入 DeepSeek 模板
                </button>
              ) : null}
            </div>
            <p className="text-xs text-ink-secondary dark:text-outline-soft">{draft.purpose}</p>
            <label className="block text-xs">
              <span className="font-mono text-[10px] text-ink-muted">模型 ID</span>
              <input
                type="text"
                value={draft.model}
                onChange={(e) => setDraft({ ...draft, model: e.target.value })}
                className="mt-1 w-full px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
              />
            </label>
            <label className="block text-xs">
              <span className="font-mono text-[10px] text-ink-muted">接口地址 BASE URL</span>
              <input
                type="text"
                value={draft.baseUrl}
                onChange={(e) => setDraft({ ...draft, baseUrl: e.target.value })}
                className="mt-1 w-full px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
              />
            </label>
            <label className="block text-xs">
              <span className="font-mono text-[10px] text-ink-muted">API KEY（留空沿用当前）</span>
              <input
                type="password"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder="sk-••••••••"
                className="mt-1 w-full px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
              />
            </label>
          </div>
          <div>
            <button
              type="button"
              onClick={() => {
                void store.saveModelRole({ ...draft, configured: true }, apiKeyInput.trim() || undefined);
                setApiKeyInput('');
              }}
              className="px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright"
            >
              保存模型配置
            </button>
          </div>
        </ChamferCard>

        <ChamferCard crosshair curveAccent className="p-5 flex flex-col justify-between gap-4">
          <div className="space-y-3.5">
            <EditorialTag label="ADVANCED // PARAMS" accent="primary" />
            <div className="grid grid-cols-2 gap-3 text-xs">
              <label className="block">
                <span className="font-mono text-[10px] text-ink-muted">最大 TOKEN</span>
                <input
                  type="number"
                  value={draft.maxTokens}
                  onChange={(e) => setDraft({ ...draft, maxTokens: Number(e.target.value) })}
                  className="mt-1 w-full px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                />
              </label>
              <label className="block">
                <span className="font-mono text-[10px] text-ink-muted">超时（秒）</span>
                <input
                  type="number"
                  value={draft.timeout}
                  onChange={(e) => setDraft({ ...draft, timeout: Number(e.target.value) })}
                  className="mt-1 w-full px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                />
              </label>
            </div>
            <label className="block text-xs">
              <span className="font-mono text-[10px] text-ink-muted">思考强度 REASONING EFFORT</span>
              <select
                value={draft.effort}
                onChange={(e) => setDraft({ ...draft, effort: e.target.value })}
                className="mt-1 w-full px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian text-xs text-ink dark:text-surface-lowest"
              >
                <option value="">默认（模型自带）</option>
                <option value="none">关闭 none</option>
                <option value="low">低 low</option>
                <option value="medium">中 medium</option>
                <option value="high">高 high</option>
              </select>
            </label>
            <div className="p-3.5 rounded-sm bg-surface-low/85 dark:bg-obsidian border border-primary/15 space-y-2">
              <div className="flex justify-between text-xs">
                <span className="font-semibold text-ink dark:text-surface-lowest">语音回复概率 (ASR/TTS)</span>
                <span className="font-mono font-bold text-primary">{asrChance}%</span>
              </div>
              <input
                type="range"
                min={0}
                max={100}
                step={5}
                value={asrChance}
                onChange={(e) => setAsrChance(Number(e.target.value))}
                className="w-full accent-primary"
              />
              <div className="font-mono text-[10px] text-ink-muted">
                识别模型：{store.asrModelName} · 无意义语音自动忽略
              </div>
            </div>
          </div>
          <div>
            <button
              type="button"
              onClick={() => {
                void store.saveAsrPolicy(asrChance);
                void store.saveModelRole({ ...draft, configured: true });
              }}
              className="px-4 py-2 rounded-sm border border-primary/30 bg-primary-soft/60 text-primary text-xs font-bold hover:bg-primary hover:text-on-primary transition-colors"
            >
              保存语音与高级参数
            </button>
          </div>
        </ChamferCard>
      </div>

      {/* Fallback Routes */}
      <ChamferCard className="p-5 space-y-4">
        <h3 className="text-sm font-bold text-ink dark:text-surface-lowest">
          自动降级通道链 · GENERATION ROUTES (① → ② → ③)
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {ROUTE_CHAINS.map((rt) => (
            <div
              key={rt.code}
              className="p-4 rounded-sm bg-surface-low/80 dark:bg-obsidian border border-outline-soft dark:border-outline/30 space-y-2.5"
            >
              <div className="flex items-center justify-between font-mono text-[10.5px]">
                <strong className="text-ink dark:text-surface-lowest">{rt.name}</strong>
                <span className="text-primary font-bold">{rt.code}</span>
              </div>
              {rt.tiers.map((tier) => (
                <div
                  key={tier.idx}
                  className={`flex items-center justify-between gap-2 px-3 py-2 rounded-sm border font-mono text-[11px] ${
                    tier.active
                      ? 'bg-primary-soft dark:bg-primary/20 border-primary/50 text-primary dark:text-secondary-bright font-bold'
                      : 'bg-surface-lowest dark:bg-obsidian-soft border-outline-soft/75 dark:border-outline/25 text-ink-secondary'
                  }`}
                >
                  <span className="truncate">
                    {tier.idx} {tier.name}
                  </span>
                  <span className="text-[10px] shrink-0 opacity-80">{tier.tag}</span>
                </div>
              ))}
            </div>
          ))}
        </div>
      </ChamferCard>
    </div>
  );
};
