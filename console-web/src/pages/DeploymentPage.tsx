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
  const [mode, setMode] = useState<'local' | 'single' | 'pair' | 'quorum'>('quorum');
  const [role, setRole] = useState<'primary' | 'standby' | 'arbiter'>('primary');
  const [peerHost, setPeerHost] = useState(isProd ? '' : '43.110.50.85');
  const [envLabel, setEnvLabel] = useState(isProd ? '正在读取…' : 'Linux');
  const [bootLabel, setBootLabel] = useState(isProd ? '正在读取…' : 'systemd 运行中');
  const [savedPlan, setSavedPlan] = useState(isProd ? '正在读取…' : '三节点仲裁 · 主节点');
  const [obsLabel, setObsLabel] = useState(isProd ? '正在读取…' : '近期记录');
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!store.backendLive) return;
    let cancelled = false;
    apiFetch<{
      plan?: { mode?: string; role?: string; arbiter_host?: string; primary_probe?: string };
      recorded?: boolean;
      launcher_phase?: string;
      observation?: { age_s: number; fresh: boolean; owner: string; epoch: number; preview: boolean } | null;
      system?: string;
    }>('/admin/api/deployment/state', { redirectOn401: false })
      .then((res) => {
        if (cancelled || !res) return;
        const modeMap: Record<string, string> = { local: '本机', single: '单台云服务器', pair: '双机手动备援', quorum: '三节点仲裁演练' };
        const phaseMap: Record<string, string> = { starting: '启动中', running: '本机启动器已拉起后台', stopped: '启动器已停止', failed: '启动器记录到失败', external: '由外部进程管理' };
        setEnvLabel(res.system === 'windows' ? 'Windows' : 'Linux');
        setBootLabel(phaseMap[res.launcher_phase || 'external'] || '由外部进程管理');
        if (res.plan?.mode && ['local', 'single', 'pair', 'quorum'].includes(res.plan.mode)) {
          setMode(res.plan.mode as typeof mode);
        }
        if (res.plan?.role && ['primary', 'standby'].includes(res.plan.role)) {
          setRole(res.plan.role as typeof role);
        }
        if (res.plan?.arbiter_host) setPeerHost(res.plan.arbiter_host);
        setSavedPlan(
          res.recorded && res.plan?.mode
            ? `${modeMap[res.plan.mode] || res.plan.mode}${res.plan.role === 'standby' ? ' · 备节点' : ' · 主节点'}`
            : '尚未保存',
        );
        const obs = res.observation;
        setObsLabel(
          obs
            ? `${obs.fresh ? '近期记录' : '记录已过期'} · ${obs.age_s} 秒前 · ${obs.preview ? '演练 · ' : ''}${obs.owner === 'primary' ? '主节点' : '备节点'} · 代次 #${obs.epoch}`
            : '无本地仲裁心跳记录',
        );
      })
      .catch(() => {
        // ignore if observer or preview
      });
    return () => {
      cancelled = true;
    };
  }, [store.backendLive]);

  const handleExport = async () => {
    if (store.backendLive) {
      setExporting(true);
      try {
        const { blob, filename } = await apiDownloadBlob('/admin/api/deployment/export', {
          mode,
          role: role === 'arbiter' ? 'primary' : role,
          arbiter_host: peerHost,
        });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
        store.addOperation('Deployment', `导出部署压缩包：${mode} / ${role}`, 'DONE');
        store.pushToast(`已导出 ${filename}`, 'ok');
      } catch (e) {
        store.pushToast(e instanceof Error ? e.message : '导出部署指南失败', 'err');
      } finally {
        setExporting(false);
      }
      return;
    }
    store.addOperation('Deployment', `导出部署指南：${mode} / ${role}`, 'DONE');
    store.pushToast(`已生成 ${mode} (${role}) 部署指南与 systemd 模板`, 'ok');
  };

  return (
    <div className="animate-page-reveal space-y-6">
      <PageBanner
        secCode="OPS-00"
        enTitle="Deployment"
        title="部署与多节点备援拓扑"
        subtitle="查看当前节点启动态与仲裁心跳，生成适用于单机、双机备援或三节点仲裁的部署指南与服务文件。"
        variant="matrix"
        right={
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-lowest dark:bg-obsidian-soft text-xs font-semibold text-ink dark:text-surface-lowest hover:border-primary hover:text-primary"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>返回运行总览</span>
          </Link>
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
            <span className="text-primary font-bold tracking-wider">QUORUM EPOCH</span>
            <span className="font-bold">
              {store.cluster.available
                ? `#${store.cluster.epoch} · ${store.cluster.onlineCount}/${store.cluster.totalCount} ALIVE`
                : '同步集群状态中…'}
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
                  <option value="local">本机单实例</option>
                  <option value="single">单台云服务器</option>
                  <option value="pair">双机手动备援</option>
                  <option value="quorum">三节点仲裁集群 (推荐)</option>
                </select>
              </label>
              <label className="block text-xs">
                <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">本节点角色</span>
                <select
                  value={role}
                  onChange={(e) => setRole(e.target.value as typeof role)}
                  className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian text-ink dark:text-surface-lowest"
                >
                  <option value="primary">主节点 PRIMARY</option>
                  <option value="standby">备节点 STANDBY</option>
                  <option value="arbiter">仲裁节点 ARBITER</option>
                </select>
              </label>
            </div>

            <label className="block text-xs">
              <span className="block font-mono text-[10.5px] text-ink-muted mb-1.5">对端同步地址 PEER ENDPOINT</span>
              <input
                type="text"
                value={peerHost}
                onChange={(e) => setPeerHost(e.target.value)}
                className="w-full px-3 py-2 rounded-sm border border-outline-soft dark:border-outline/40 bg-surface-low dark:bg-obsidian font-mono text-xs text-ink dark:text-surface-lowest"
              />
            </label>

            <div className="p-3.5 rounded-sm bg-obsidian/95 text-surface-lowest font-mono text-[11px] leading-relaxed border border-primary/30 space-y-1">
              <div className="text-[9.5px] text-primary-soft tracking-widest uppercase">PREVIEW // qingyi-cluster.service</div>
              <div className="text-surface-lowest/90">MODE={mode.toUpperCase()} · ROLE={role.toUpperCase()}</div>
              <div className="text-surface-lowest/75">PEER_SYNC=https://{peerHost}/v1/quorum/heartbeat</div>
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
