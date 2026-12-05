import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, X } from 'lucide-react';
import { apiFetch } from '../api/client';
import { EditorialTag } from './SanctumDecor';

export interface QrLoginModalProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly onRefreshNotify: (msg: string) => void;
  readonly backendLive?: boolean;
}

interface NapcatStatus {
  readonly state?: string;
  readonly online?: boolean;
  readonly has_qr?: boolean;
  readonly user_id?: string;
  readonly nickname?: string;
  readonly backend_name?: string;
}

export const QrLoginModal: React.FC<QrLoginModalProps> = ({
  open,
  onClose,
  onRefreshNotify,
  backendLive = false,
}) => {
  const [seed, setSeed] = useState(1);
  const [status, setStatus] = useState<NapcatStatus | null>(null);
  const [qrBroken, setQrBroken] = useState(false);

  const loadStatus = useCallback(async () => {
    if (!backendLive) return;
    try {
      const res = await apiFetch<{ data?: NapcatStatus }>('/admin/api/bot/napcat/status');
      if (res?.data) setStatus(res.data);
    } catch {
      // ignore
    }
  }, [backendLive]);

  useEffect(() => {
    if (open) {
      setQrBroken(false);
      void loadStatus();
    }
  }, [open, loadStatus]);

  if (!open) return null;

  const isOnline = status ? Boolean(status.online) : true;
  const displayNick = status?.nickname || '清漪';
  const displayUid = status?.user_id || '已连接';

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-50 bg-obsidian/45 backdrop-blur-sm flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label="QQ 扫码登录状态"
    >
      <div className="w-full max-w-lg bg-surface-lowest dark:bg-obsidian-soft border border-outline-soft dark:border-outline/40 rounded-md shadow-2xl overflow-hidden">
        <div className="h-[3px] bg-gradient-to-r from-primary via-secondary-bright to-crimson" />
        <div className="flex items-center justify-between px-5 py-4 border-b border-outline-soft dark:border-outline/30">
          <div className="flex items-center gap-2.5">
            <EditorialTag label="NAPCAT // QQ" accent={isOnline ? 'emerald' : 'crimson'} />
            <strong className="text-sm font-bold text-ink dark:text-surface-lowest">
              QQ 登录态与扫码通道
            </strong>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="p-1 text-ink-muted hover:text-primary"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 flex flex-col sm:flex-row gap-5">
          {/* Live NapCat QR image in production (fallback geometric preview when no QR active) */}
          <div className="w-44 h-44 shrink-0 mx-auto sm:mx-0 rounded-md border border-outline-soft bg-surface-low p-3 flex flex-col items-center justify-center relative overflow-hidden">
            {backendLive && !qrBroken && (!isOnline || status?.has_qr) ? (
              <img
                src={`/admin/api/bot/napcat/qr?t=${seed}`}
                alt="QQ 扫码登录二维码"
                onError={() => setQrBroken(true)}
                className="w-36 h-36 object-contain rounded-sm"
              />
            ) : (
              <>
                <div className="grid grid-cols-7 gap-1 w-28 h-28">
                  {Array.from({ length: 49 }).map((_, idx) => {
                    const on =
                      idx < 7 ||
                      idx % 7 === 0 ||
                      (idx + seed * 3) % 3 === 0 ||
                      (idx > 20 && idx < 28 && idx % 2 === 0);
                    return (
                      <span
                        key={idx}
                        className={`rounded-[1px] ${on ? 'bg-obsidian' : 'bg-transparent'}`}
                      />
                    );
                  })}
                </div>
                <span className="mt-2 font-mono text-[9.5px] text-ink-muted">
                  {isOnline ? 'SESSION ONLINE' : `SESSION #${4090 + seed}`}
                </span>
              </>
            )}
          </div>

          <div className="flex-1 flex flex-col justify-between gap-3 min-w-0">
            <div>
              <div
                className={`inline-flex items-center gap-1.5 text-sm font-bold mb-1.5 ${
                  isOnline ? 'text-emerald' : 'text-amber'
                }`}
              >
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>
                  {isOnline
                    ? `当前账号在线 · ${displayNick}${displayUid ? ` (${displayUid})` : ''}`
                    : `等待扫码 / 重连 (${status?.state || 'offline'})`}
                </span>
              </div>
              <p className="text-xs text-ink-secondary dark:text-outline-soft leading-relaxed">
                手机 QQ → 扫一扫即可完成重连。二维码每 2 分钟自动轮换；如 NapCat 提示风控需要扫码，健康检查仅报警而不强行重启进程。
              </p>
              <div className="mt-3 p-2.5 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft dark:border-outline/30 font-mono text-[10.5px] text-ink-secondary dark:text-outline-soft break-all">
                SSH 隧道：ssh -L 6099:127.0.0.1:6099 root@&lt;HOST&gt;
              </div>
            </div>

            <div className="flex items-center gap-2 pt-2">
              <button
                type="button"
                onClick={() => {
                  setQrBroken(false);
                  setSeed((s) => s + 1);
                  void loadStatus();
                  onRefreshNotify('已刷新最新扫码会话状态');
                }}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-primary text-on-primary text-xs font-semibold hover:bg-primary-bright transition-colors"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>刷新状态 / 换一张</span>
              </button>
              <button
                type="button"
                onClick={onClose}
                className="px-3 py-1.5 rounded-md border border-outline-soft dark:border-outline/40 text-xs font-semibold text-ink-secondary hover:border-primary hover:text-primary transition-colors"
              >
                关闭
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
