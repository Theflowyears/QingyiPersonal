import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Download } from 'lucide-react';
import { apiDownloadBlob, apiFetch, getBootConfig } from '../api/client';
import { type ConsoleStore } from '../hooks/useConsoleStore';
import { ChamferCard, EditorialTag, PageBanner } from '../components/SanctumDecor';

export interface DeploymentPageProps {
  readonly store: ConsoleStore;
}

export const DeploymentPage: React.FC<DeploymentPageProps> = ({ store }) => {
  const isProd = getBootConfig().production;
  const [mode, setMode] = useState<'local' | 'single' | 'pair' | 'quorum'>('single');
  const [role, setRole] = useState<'primary' | 'standby'>('primary');
  const [appDir, setAppDir] = useState('/opt/qqbot');
  const [serviceUser, setServiceUser] = useState('qingyi');
  const [peerHost, setPeerHost] = useState('');
  const [arbiterUser, setArbiterUser] = useState('qingyi-ha');
  const [primaryProbe, setPrimaryProbe] = useState('');
  const [envLabel, setEnvLabel] = useState(isProd ? '正在读取…' : 'Linux');
  const [bootLabel, setBootLabel] = useState(isProd ? '正在读取…' : 'systemd 运行中');
  const [savedPlan, setSavedPlan] = useState(isProd ? '正在读取…' : '单台云服务器 · 主节点');
  const [obsLabel, setObsLabel] = useState(isProd ? '正在读取…' : '单机运行，无仲裁记录');
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!store.backendLive) return;
    let cancelled = false;
    apiFetch<{
      plan?: {
        mode?: string;
        role?: string;
        app_dir?: string;
        service_user?: string;
        arbiter_host?: string;
        arbiter_user?: string;
        primary_probe?: string;
      };
      recorded?: boolean;
      launcher_phase?: string;
      observation?: { age_s: number; fresh: boolean; owner: string; epoch: number; preview: boolean } | null;
      system?: string;
    }>('/admin/api/deployment/state', { redirectOn401: false })
      .then((res) => {
        if (cancelled || !res) return;
        const modeMap: Record<string, string> = { local: '本机单实例', single: '单台云服务器', pair: '双机手动备援', quorum: '三节点仲裁演练' };
        const phaseMap: Record<string, string> = { starting: '启动中', running: '本机启动器已拉起后台', stopped: '启动器已停止', failed: '启动器记录到失败', external: '由外部进程管理' };
        setEnvLabel(res.system === 'windows' ? 'Windows' : 'Linux');
        setBootLabel(phaseMap[res.launcher_phase || 'external'] || '由外部进程管理');
        if (res.plan?.mode && ['local', 'single', 'pair', 'quorum'].includes(res.plan.mode)) {
          if (!res.recorded && res.system === 'windows') {
            setMode('local');
          } else {
            setMode(res.plan.mode as typeof mode);
          }
        } else if (res.system === 'windows') {
          setMode('local');
        }
        if (res.plan?.role && ['primary', 'standby'].includes(res.plan.role)) {
          setRole(res.plan.role as typeof role);
        }
        if (res.plan?.app_dir) setAppDir(res.plan.app_dir);
        if (res.plan?.service_user) setServiceUser(res.plan.service_user);
        if (res.plan?.arbiter_host) setPeerHost(res.plan.arbiter_host);
        if (res.plan?.arbiter_user) setArbiterUser(res.plan.arbiter_user);
        if (res.plan?.primary_probe) setPrimaryProbe(res.plan.primary_probe);
        setSavedPlan(
          res.recorded && res.plan?.mode
            ? `${modeMap[res.plan.mode] || res.plan.mode}${res.plan.role === 'standby' ? ' · 备节点' : ' · 主节点'}`
            : '尚未保存（默认单台 / 本机）',
        );
        const obs = res.observation;
        setObsLabel(
          obs
            ? `${obs.fresh ? '近期记录' : '记录已过期'} · ${obs.age_s} 秒前 · ${obs.preview ? '演练 · ' : ''}${obs.owner === 'primary' ? '主节点' : '备节点'} · 代次 #${obs.epoch}`
            : '单机运行，无本地仲裁心跳记录',
        );
      })
      .catch(() => {
        // ignore if observer or preview
      });
    return () => {
      cancelled = true;
    };
  }, [store.backendLive]);

  const buildPayload = (): Record<string, string> => {
    const payload: Record<string, string> = { mode };
    if (mode === 'pair' || mode === 'quorum') {
      payload.role = role;
    } else {
      payload.role = 'primary';
    }
    if (mode !== 'local') {
      if (appDir.trim()) payload.app_dir = appDir.trim();
      if (serviceUser.trim()) payload.service_user = serviceUser.trim();
    }
    if (mode === 'quorum') {
      if (peerHost.trim()) payload.arbiter_host = peerHost.trim();
      if (arbiterUser.trim()) payload.arbiter_user = arbiterUser.trim();
      if (primaryProbe.trim()) payload.primary_probe = primaryProbe.trim();
    }
    return payload;
  };

  const handleExport = async () => {
    if (store.backendLive) {
      setExporting(true);
      try {
        const { blob, filename } = await apiDownloadBlob('/admin/api/deployment/export', buildPayload());
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
        store.addOperation('Deployment', `导出部署压缩包：${mode}`, 'DONE');
        store.pushToast(`已导出 ${filename}`, 'ok');
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '导出部署指南失败', 'err');
      } finally {
        setExporting(false);
      }
      return;
    }
    store.addOperation('Deployment', `导出部署指南：${mode}`, 'DONE');
    store.pushToast(`已生成 ${mode} 部署指南与服务模板`, 'ok');
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="OPS-00"
        enTitle="Deployment"
        title="部署与多节点扩展"
        subtitle="初始默认本机或单台云服务器即可直接上线。后续如有多台服务器，可随时在此自定义两台热备或三节点仲裁服务模板。"
        variant="matrix"
        right={
          <div className="flex items-center gap-2 flex-wrap">
            <a
              href="/admin/connections"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-sm border border-primary/35 bg-primary-soft/60 dark:bg-obsidian-soft text-xs font-semibold text-primary hover:bg-primary hover:text-on-primary transition-colors"
            >
              <span>QQ / NapCat 连接引导</span>
            </a>
            <a
              href="/setup"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary"
            >
              <span>首次配置向导</span>
            </a>
            <Link
              to="/"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>返回运行总览</span>
            </Link>
          </div>
        }
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
        <ChamferCard crosshair className="lg:col-span-5 p-5 flex flex-col justify-between gap-4">
          <div className="space-y-3">
            <EditorialTag label="LOCAL NODE // STATE" accent="emerald" />
            <h3 className="text-base font-bold text-ink dark:text-surface-lowest">当前节点状态</h3>
            <dl className="space-y-2.5 pt-1 text-xs">
              {[
                ['运行环境', envLabel],
                ['启动状态', bootLabel],
                ['已保存的部署方式', savedPlan],
                ['仲裁心跳回执', obsLabel],
              ].map(([k, v]) => (
                <div
                  key={k}
                  className="p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25"
                >
                  <dt className="font-mono text-[10px] text-ink-muted">{k}</dt>
                  <dd className="font-semibold text-ink dark:text-surface-lowest mt-1">{v}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div className="p-3 rounded-sm bg-gradient-to-r from-[#eaf2ff] to-[#f6f9ff] dark:bg-obsidian border border-primary/20 text-ink dark:text-surface-lowest flex items-center justify-between text-[10.5px] font-mono">
            <span className="text-primary font-bold tracking-wider">TOPOLOGY STATUS</span>
            <span className="font-bold">
              {store.cluster.available
                ? `EPOCH #${store.cluster.epoch} · ${store.cluster.onlineCount}/${store.cluster.totalCount} ALIVE`
                : '单机 / 单台默认运行中'}
            </span>
          </div>
        </ChamferCard>

        <ChamferCard crosshair className="lg:col-span-7 p-5 flex flex-col justify-between gap-4">
          <div className="space-y-4">
            <EditorialTag label="TOPOLOGY // GENERATOR" accent="primary" />
            <h3 className="text-base font-bold text-ink dark:text-surface-lowest">
              生成部署指南与服务模板
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <label className="block text-xs">
                <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">部署拓扑模式</span>
                <select
                  value={mode}
                  onChange={(e) => setMode(e.target.value as typeof mode)}
                  className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest"
                >
                  <option value="local">本机电脑运行（Windows / Linux）</option>
                  <option value="single">一台云服务器 · 默认推荐</option>
                  <option value="pair">两台云服务器 · 手动备援（可选）</option>
                  <option value="quorum">三台云服务器 · 独立仲裁（进阶自定义）</option>
                </select>
              </label>
              {mode === 'pair' || mode === 'quorum' ? (
                <label className="block text-xs">
                  <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">本节点角色</span>
                  <select
                    value={role}
                    onChange={(e) => setRole(e.target.value as typeof role)}
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest"
                  >
                    <option value="primary">主节点 PRIMARY</option>
                    <option value="standby">备节点 STANDBY</option>
                  </select>
                </label>
              ) : (
                <div className="p-3 rounded-sm bg-surface-low dark:bg-obsidian border border-outline-soft/75 dark:border-outline/25 text-xs text-ink-secondary dark:text-outline-soft flex items-center">
                  {mode === 'local'
                    ? '本机单实例无需额外服务模板，可用快速启动脚本或 EXE 随时启停。'
                    : '单台云服务器默认导出标准 systemd unit（qqbot.service），适合绝大多数个人部署。'}
                </div>
              )}
            </div>

            {mode !== 'local' ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <label className="block text-xs">
                  <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">源码安装目录 APP_DIR</span>
                  <input
                    type="text"
                    value={appDir}
                    onChange={(e) => setAppDir(e.target.value)}
                    placeholder="/opt/qqbot"
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                  />
                </label>
                <label className="block text-xs">
                  <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">Linux 服务用户名 SERVICE_USER</span>
                  <input
                    type="text"
                    value={serviceUser}
                    onChange={(e) => setServiceUser(e.target.value)}
                    placeholder="qingyi"
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                  />
                </label>
              </div>
            ) : null}

            {mode === 'quorum' ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <label className="block text-xs">
                  <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">仲裁节点域名或 IP</span>
                  <input
                    type="text"
                    value={peerHost}
                    onChange={(e) => setPeerHost(e.target.value)}
                    placeholder="arbiter.example.com"
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                  />
                </label>
                <label className="block text-xs">
                  <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">仲裁节点 SSH 用户</span>
                  <input
                    type="text"
                    value={arbiterUser}
                    onChange={(e) => setArbiterUser(e.target.value)}
                    placeholder="qingyi-ha"
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                  />
                </label>
                <label className="block text-xs sm:col-span-2">
                  <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">主节点 HTTPS 探测地址</span>
                  <input
                    type="url"
                    value={primaryProbe}
                    onChange={(e) => setPrimaryProbe(e.target.value)}
                    placeholder="https://primary.example.com/admin/login"
                    className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
                  />
                </label>
              </div>
            ) : null}

            <div className="p-3.5 rounded-sm bg-obsidian/95 text-surface-lowest font-mono text-[11px] leading-relaxed border border-primary/30 space-y-1">
              <div className="text-[9.5px] text-primary-soft tracking-widest uppercase">PREVIEW // qqbot.service</div>
              <div className="text-surface-lowest/90">
                MODE={mode.toUpperCase()}
                {mode === 'pair' || mode === 'quorum' ? ` · ROLE=${role.toUpperCase()}` : ''}
                {mode !== 'local' ? ` · DIR=${appDir || '/opt/qqbot'}` : ''}
              </div>
              {mode === 'quorum' ? (
                <div className="text-surface-lowest/75">
                  ARBITER={peerHost || 'arbiter.example.com'} · USER={arbiterUser || 'qingyi-ha'}
                </div>
              ) : (
                <div className="text-surface-lowest/75">
                  {mode === 'local'
                    ? 'RUNTIME=LOCAL_QUICKSTART (Windows EXE / install-linux.sh)'
                    : 'SYSTEMD=qqbot.service · LOOPBACK=127.0.0.1'}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center justify-between pt-1">
            <span className="font-mono text-[10px] text-ink-muted">SYSTEMD + LAUNCHER BUNDLE · UTF-8</span>
            <button
              type="button"
              disabled={exporting}
              onClick={() => void handleExport()}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-sm bg-primary text-on-primary text-xs font-bold hover:bg-primary-bright transition-colors disabled:opacity-60"
            >
              <Download className="w-4 h-4" />
              <span>{exporting ? '正在打包…' : '下载指南与服务模板'}</span>
            </button>
          </div>
        </ChamferCard>
      </div>
    </div>
  );
};
