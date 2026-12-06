import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ExternalLink, Image as ImageIcon, Mic, Send, Sparkles, Trash2 } from 'lucide-react';
import { apiFetch, formatClockTime, getBootConfig } from '../api/client';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';

export interface DirectChatPageProps {
  readonly store: ConsoleStore;
}

interface ChatMsg {
  readonly id: string;
  readonly role: 'user' | 'assistant';
  readonly text: string;
  readonly ts: number;
  readonly status?: string;
  readonly elapsed_ms?: number;
}

export const DirectChatPage: React.FC<DirectChatPageProps> = ({ store }) => {
  const boot = getBootConfig();
  const [messages, setMessages] = useState<ChatMsg[]>(
    boot.production
      ? []
      : [
          {
            id: 'demo-1',
            role: 'assistant',
            text: `你好呀，这里是 ${store.botName} 的独立 PWA 直连通道。不经过 QQ 协议端，文字、图片与语音消息均可 24×7 实时送达。`,
            ts: Math.floor(Date.now() / 1000) - 60,
          },
        ],
  );
  const [loadingHistory, setLoadingHistory] = useState(boot.production);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [brainOnline, setBrainOnline] = useState(store.overview.directChatOnline);
  const [processing, setProcessing] = useState(false);
  const feedRef = useRef<HTMLDivElement | null>(null);

  const loadHistory = useCallback(async () => {
    if (!store.backendLive) return;
    try {
      const res = await apiFetch<{
        ok?: boolean;
        brain_online?: boolean;
        processing?: boolean;
        messages?: Array<{ id: string; role: 'user' | 'assistant'; text?: string; transcript?: string; ts: number; status?: string; elapsed_ms?: number }>;
      }>('/admin/api/direct-chat/history');
      if (res?.ok) {
        setBrainOnline(Boolean(res.brain_online));
        setProcessing(Boolean(res.processing));
        if (Array.isArray(res.messages)) {
          setMessages(
            res.messages.map((m) => ({
              id: String(m.id),
              role: m.role,
              text: m.text || m.transcript || '',
              ts: Number(m.ts || 0),
              status: m.status,
              elapsed_ms: m.elapsed_ms,
            })),
          );
        }
      }
    } catch {
      // ignore transient network errors
    } finally {
      setLoadingHistory(false);
    }
  }, [store.backendLive]);

  useEffect(() => {
    void loadHistory();
    if (!store.backendLive) return;
    const t = window.setInterval(() => {
      if (!document.hidden) void loadHistory();
    }, 2500);
    return () => window.clearInterval(t);
  }, [loadHistory, store.backendLive]);

  useEffect(() => {
    if (feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight;
    }
  }, [messages.length]);

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      if (store.backendLive) {
        await apiFetch('/admin/api/direct-chat/send', {
          method: 'POST',
          body: { text },
          csrf: false,
        });
        setInput('');
        await loadHistory();
      } else {
        const now = Math.floor(Date.now() / 1000);
        setMessages((prev) => [
          ...prev,
          { id: `u-${now}`, role: 'user', text, ts: now },
          { id: `a-${now + 1}`, role: 'assistant', text: `已通过直连通道收到：「${text}」。正式部署后点击右上角即可安装为独立桌面/手机 PWA 应用。`, ts: now + 1, elapsed_ms: 420 },
        ]);
        setInput('');
      }
    } catch (err) {
      store.pushToast(err instanceof Error ? err.message : '发送失败', 'err');
    } finally {
      setSending(false);
    }
  };

  const handleClear = async () => {
    if (store.backendLive) {
      try {
        await apiFetch('/admin/api/direct-chat/clear', { method: 'POST', body: {}, csrf: false });
        setMessages([]);
        store.pushToast('已清空直连记录', 'ok');
      } catch (err) {
        store.pushToast(err instanceof Error ? err.message : '清空失败', 'err');
      }
      return;
    }
    setMessages([]);
    store.pushToast('已清空本地预览消息');
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="PWA-00"
        enTitle="Direct Link"
        variant="halo"
        title="PWA 独立直连私聊通道"
        subtitle="绕过 QQ / NapCat 协议风控，24×7 在线对话，支持图文语音与桌面/手机独立安装。"
        right={
          <div className="flex items-center gap-2">
            <a
              href={boot.chatUrl}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm klein-monolith text-on-primary text-xs font-bold shadow-monolith hover:brightness-105"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              <span>打开独立 PWA 窗口</span>
            </a>
            <button
              type="button"
              onClick={() => void handleClear()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink-secondary hover:border-crimson hover:text-crimson"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>清空</span>
            </button>
          </div>
        }
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
        <div className="lg:col-span-4 relative overflow-hidden rounded-md klein-monolith text-on-primary p-5 shadow-monolith flex flex-col justify-between gap-4">
          <div className="space-y-3 relative z-10">
            <EditorialTag label="CHANNEL // 24×7 DIRECT" accent="emerald" />
            <h3 className="text-2xl font-bold">{store.botName} · 直连通道</h3>
            <p className="text-xs text-on-primary/85 leading-relaxed">
              独立于 QQ 网关运行。如需使用完整离线缓存、主屏幕安装、语音录制与图片灯箱，建议直接打开独立 PWA 窗口（{boot.chatUrl}）。
            </p>
          </div>
          <div className="space-y-2 relative z-10 font-mono text-xs pt-3 border-t border-on-primary/20">
            <div className="flex justify-between">
              <span className="text-on-primary/75">会话服务</span>
              <span className="font-bold">{brainOnline ? 'ONLINE · 在线' : 'STANDBY · 待机'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-on-primary/75">QQ 通道状态</span>
              <span className="font-bold">{store.overview.onebotOnline ? 'CONNECTED' : 'INDEPENDENT'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-on-primary/75">快捷入口</span>
              <span className="font-bold">/chat · /admin/chat</span>
            </div>
          </div>
        </div>

        <ChamferCard crosshair className="lg:col-span-8 p-5 flex flex-col justify-between min-h-[460px]">
          <div ref={feedRef} className="flex-1 overflow-y-auto space-y-3 pr-1 max-h-[360px]">
            {loadingHistory ? (
              <div className="h-full flex flex-col items-center justify-center text-center py-12 text-ink-muted font-mono text-xs animate-pulse">
                正在同步直连对话历史…
              </div>
            ) : messages.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center py-12 text-ink-muted">
                <Sparkles className="w-8 h-8 text-primary mb-2" />
                <p className="text-sm font-semibold text-ink dark:text-surface-lowest">和 {store.botName} 聊一会儿</p>
                <p className="text-xs mt-1">在下方输入消息，或打开独立 PWA 窗口发送图片与语音。</p>
              </div>
            ) : (
              messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}
                >
                  <div
                    className={`max-w-[82%] px-4 py-2.5 rounded-md text-xs leading-relaxed ${
                      m.role === 'user'
                        ? 'klein-monolith text-on-primary shadow-sm'
                        : 'bg-surface-low/90 dark:bg-obsidian border border-primary/15 border-l-2 border-l-primary text-ink dark:text-surface-lowest'
                    }`}
                  >
                    {m.text}
                  </div>
                  <span className="font-mono text-[10px] text-ink-muted mt-1 px-1">
                    {formatClockTime(m.ts)}
                    {m.elapsed_ms ? ` · ${(m.elapsed_ms / 1000).toFixed(1)}s` : ''}
                  </span>
                </div>
              ))
            )}
            {processing ? (
              <div className="font-mono text-xs text-primary animate-pulse">正在思考并生成回复…</div>
            ) : null}
          </div>

          <div className="pt-3 mt-3 border-t border-outline-soft/70 dark:border-outline/25 space-y-2.5">
            <div className="flex flex-wrap gap-1.5">
              {['香港今天天气怎么样', '你刚在干嘛呀', '帮我抽一张塔罗牌'].map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => setInput(prompt)}
                  className="px-2.5 py-1 rounded-sm border border-primary/20 bg-primary-soft/50 text-primary text-[11px] font-semibold hover:bg-primary hover:text-on-primary transition-colors"
                >
                  {prompt}
                </button>
              ))}
            </div>
            <form onSubmit={(e) => void handleSend(e)} className="flex items-center gap-2">
              <a
                href={boot.chatUrl}
                title="在独立 PWA 窗口中上传图片与录制语音"
                className="inline-flex items-center justify-center w-9 h-9 rounded-sm border border-outline-soft dark:border-outline/40 text-ink-secondary hover:border-primary hover:text-primary shrink-0"
              >
                <ImageIcon className="w-4 h-4" />
              </a>
              <a
                href={boot.chatUrl}
                title="在独立 PWA 窗口中录制语音"
                className="inline-flex items-center justify-center w-9 h-9 rounded-sm border border-outline-soft dark:border-outline/40 text-ink-secondary hover:border-primary hover:text-primary shrink-0"
              >
                <Mic className="w-4 h-4" />
              </a>
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="输入直连消息…"
                className="flex-1 px-3 py-2 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-low dark:bg-obsidian text-xs text-ink dark:text-surface-lowest focus:outline-none focus:border-primary"
              />
              <button
                type="submit"
                disabled={sending || !input.trim()}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright disabled:opacity-50"
              >
                <Send className="w-3.5 h-3.5" />
                <span>发送</span>
              </button>
            </form>
          </div>
        </ChamferCard>
      </div>
    </div>
  );
};
