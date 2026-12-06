/**
 * Production Flask API client for Qingyi Sanctum Console.
 * Handles session cookies, X-CSRF-Token injection, observer read-only errors,
 * and automatic detection of live Flask backend vs standalone Vite preview.
 */

export interface SanctumBootConfig {
  readonly botName: string;
  readonly basePath: string;
  readonly chatUrl: string;
  readonly classicUrl: string;
  readonly logoutUrl: string;
  readonly deploymentUrl: string;
  readonly production: boolean;
  readonly role?: 'admin' | 'observer';
  readonly username?: string;
}

declare global {
  interface Window {
    __SANCTUM_BOOT__?: Partial<SanctumBootConfig>;
  }
}

export function getBootConfig(): SanctumBootConfig {
  const b = typeof window !== 'undefined' ? window.__SANCTUM_BOOT__ : undefined;
  return {
    botName: b?.botName || '清漪',
    basePath: b?.basePath ?? '',
    chatUrl: b?.chatUrl || '/admin/chat',
    classicUrl: b?.classicUrl || '/admin/classic',
    logoutUrl: b?.logoutUrl || '/admin/logout',
    deploymentUrl: b?.deploymentUrl || '/admin/deployment',
    production: Boolean(b?.production),
    role: b?.role === 'observer' ? 'observer' : b?.role === 'admin' ? 'admin' : undefined,
    username: b?.username || '',
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let cachedCsrfToken = '';
let csrfPromise: Promise<string> | null = null;

export function setCsrfToken(token: string) {
  if (token) cachedCsrfToken = token;
}

export async function ensureCsrfToken(): Promise<string> {
  if (cachedCsrfToken) return cachedCsrfToken;
  if (!csrfPromise) {
    csrfPromise = fetch('/admin/api/bot/effective-config', {
      credentials: 'same-origin',
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.control_csrf) cachedCsrfToken = String(d.control_csrf);
        return cachedCsrfToken;
      })
      .catch(() => '')
      .finally(() => {
        csrfPromise = null;
      });
  }
  return csrfPromise;
}

export interface ApiRequestOptions {
  readonly method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  readonly body?: unknown;
  readonly formData?: FormData;
  readonly csrf?: boolean;
  readonly timeoutMs?: number;
  readonly redirectOn401?: boolean;
}

export async function apiFetch<T = Record<string, unknown>>(
  url: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const method = options.method || 'GET';
  const headers: Record<string, string> = {};

  if (options.body !== undefined && !options.formData) {
    headers['Content-Type'] = 'application/json';
  }

  if (method !== 'GET' && options.csrf !== false) {
    const token = await ensureCsrfToken();
    if (token) headers['X-CSRF-Token'] = token;
  }

  const controller = new AbortController();
  const timeout = window.setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? (method === 'GET' ? 10000 : 25000),
  );

  try {
    const resp = await fetch(url, {
      method,
      credentials: 'same-origin',
      cache: 'no-store',
      headers,
      body: options.formData ?? (options.body !== undefined ? JSON.stringify(options.body) : undefined),
      signal: controller.signal,
    });

    if (resp.status === 401) {
      const boot = getBootConfig();
      if (boot.production && options.redirectOn401 !== false) {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.assign(`/admin/login?next=${next}`);
      }
      throw new ApiError('登录会话已过期，请重新登录', 401, 'unauthorized');
    }

    const contentType = resp.headers.get('content-type') || '';
    if (!contentType.includes('application/json')) {
      if (!resp.ok) {
        throw new ApiError(`请求失败 (HTTP ${resp.status})`, resp.status);
      }
      return {} as T;
    }

    const data = await resp.json();
    if (!resp.ok) {
      if (resp.status === 403 && data?.error === 'observer_readonly') {
        throw new ApiError('观察员权限仅可查看，无法修改配置', 403, 'observer_readonly');
      }
      const msg =
        (typeof data?.message === 'string' && data.message) ||
        (typeof data?.error === 'string' && data.error) ||
        `请求失败 (HTTP ${resp.status})`;
      throw new ApiError(msg, resp.status, typeof data?.error === 'string' ? data.error : undefined);
    }

    return data as T;
  } finally {
    window.clearTimeout(timeout);
  }
}

export async function apiDownloadBlob(url: string, body?: unknown): Promise<{ blob: Blob; filename: string }> {
  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    const token = await ensureCsrfToken();
    if (token) headers['X-CSRF-Token'] = token;
  }
  const resp = await fetch(url, {
    method: body !== undefined ? 'POST' : 'GET',
    credentials: 'same-origin',
    cache: 'no-store',
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!resp.ok) {
    let msg = `导出失败 (HTTP ${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.error) msg = String(data.error);
    } catch {
      // ignore
    }
    throw new ApiError(msg, resp.status);
  }
  const cd = resp.headers.get('content-disposition') || '';
  const match = cd.match(/filename="?([^";]+)"?/i);
  const filename = match?.[1] || 'QingyiPersonal-export.zip';
  const blob = await resp.blob();
  return { blob, filename };
}

export function formatRelativeTime(tsSeconds?: number | null): string {
  if (!tsSeconds || !Number.isFinite(tsSeconds)) return '暂无记录';
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSeconds));
  if (diff < 60) return `${diff} 秒前`;
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  return `${Math.floor(diff / 86400)} 天前`;
}

export function formatClockTime(tsSeconds?: number | null): string {
  if (!tsSeconds || !Number.isFinite(tsSeconds)) return '--:--';
  const d = new Date(tsSeconds * 1000);
  if (!Number.isFinite(d.getTime())) return '--:--';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function formatUptime(seconds?: number | null): string {
  if (!seconds || !Number.isFinite(seconds) || seconds <= 0) return '0.0h';
  const hours = seconds / 3600;
  if (hours < 24) return `${hours.toFixed(1)}h`;
  return `${hours.toFixed(1)}h`;
}
