import React, { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { getBootConfig } from './api/client';
import { NAV_ITEMS, type CommandItem } from './data/mockData';
import { useClock } from './hooks/useClock';
import { useCommandPalette } from './hooks/useCommandPalette';
import { useConsoleStore } from './hooks/useConsoleStore';
import { TopCommandBar } from './components/TopCommandBar';
import { SideNavRail } from './components/SideNavRail';
import { MobileBottomNav } from './components/MobileBottomNav';
import { CommandPaletteModal } from './components/CommandPaletteModal';
import { QrLoginModal } from './components/QrLoginModal';
import { ToastStack } from './components/ToastStack';
import { CathedralBackdrop } from './components/SanctumDecor';
import { OverviewPage } from './pages/OverviewPage';

const QingyiPage = lazy(() => import('./pages/QingyiPage').then((m) => ({ default: m.QingyiPage })));
const MonitorPage = lazy(() => import('./pages/MonitorPage').then((m) => ({ default: m.MonitorPage })));
const PersonaPage = lazy(() => import('./pages/PersonaPage').then((m) => ({ default: m.PersonaPage })));
const MemoryPage = lazy(() => import('./pages/MemoryPage').then((m) => ({ default: m.MemoryPage })));
const EmojisPage = lazy(() => import('./pages/EmojisPage').then((m) => ({ default: m.EmojisPage })));
const ModelsPage = lazy(() => import('./pages/ModelsPage').then((m) => ({ default: m.ModelsPage })));
const StylePage = lazy(() => import('./pages/StylePage').then((m) => ({ default: m.StylePage })));
const AdvancedPage = lazy(() => import('./pages/AdvancedPage').then((m) => ({ default: m.AdvancedPage })));
const VisitsPage = lazy(() => import('./pages/VisitsPage').then((m) => ({ default: m.VisitsPage })));
const TrainingPage = lazy(() => import('./pages/TrainingPage').then((m) => ({ default: m.TrainingPage })));
const LoginPage = lazy(() => import('./pages/LoginPage').then((m) => ({ default: m.LoginPage })));
const DeploymentPage = lazy(() => import('./pages/DeploymentPage').then((m) => ({ default: m.DeploymentPage })));
const DirectChatPage = lazy(() => import('./pages/DirectChatPage').then((m) => ({ default: m.DirectChatPage })));

const RouteFallback: React.FC = () => (
  <div className="space-y-4 animate-pulse py-4" aria-busy="true" aria-label="页面模块加载中">
    <div className="h-28 rounded-md bg-surface-lowest/80 dark:bg-obsidian-soft/80 border border-primary/15" />
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <div className="h-32 rounded-md bg-surface-lowest/75 dark:bg-obsidian-soft/75 border border-outline-soft/60" />
      <div className="h-32 rounded-md bg-surface-lowest/75 dark:bg-obsidian-soft/75 border border-outline-soft/60" />
      <div className="h-32 rounded-md bg-surface-lowest/75 dark:bg-obsidian-soft/75 border border-outline-soft/60" />
    </div>
  </div>
);

export interface ConsoleShellProps {
  readonly className?: string;
}

const ConsoleShell: React.FC<ConsoleShellProps> = ({ className = '' }) => {
  const location = useLocation();
  const navigate = useNavigate();
  const clock = useClock();
  const store = useConsoleStore();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(() => {
    try {
      return localStorage.getItem('ceylan_theme') === 'abyss';
    } catch {
      return false;
    }
  });
  const boot = getBootConfig();

  useEffect(() => {
    document.documentElement.classList.toggle('dark', darkMode);
    try {
      localStorage.setItem('ceylan_theme', darkMode ? 'abyss' : 'daylight');
    } catch {
      // ignore storage errors
    }
  }, [darkMode]);

  useEffect(() => {
    window.scrollTo(0, 0);
    const p = location.pathname;
    if (p === '/persona') void store.ensureScope('persona');
    else if (p === '/memory') void store.ensureScope('memory');
    else if (p === '/emojis') void store.ensureScope('emojis');
    else if (p === '/models' || p === '/advanced') void store.ensureScope('models');
    else if (p === '/qingyi') void store.ensureScope('qingyi');
  }, [location.pathname, store.ensureScope]);

  const handleSelectCommand = useCallback(
    (item: CommandItem) => {
      if (item.externalUrl && boot.production) {
        window.location.assign(item.externalUrl);
        return;
      }
      navigate(item.pane ? `${item.path}?pane=${item.pane}` : item.path);
    },
    [boot.production, navigate],
  );

  const cmd = useCommandPalette(handleSelectCommand);

  if (location.pathname === '/login') {
    return (
      <>
        <Suspense fallback={<RouteFallback />}>
          <LoginPage onNotify={(msg) => store.pushToast(msg, 'ok')} />
        </Suspense>
        <ToastStack toasts={store.toasts} />
      </>
    );
  }

  const currentNav =
    NAV_ITEMS.find((item) => item.path === location.pathname) ||
    (location.pathname === '/deployment'
      ? { secCode: 'OPS-00', label: '部署与备援' }
      : location.pathname === '/chat'
      ? { secCode: 'PWA-00', label: 'PWA 直连私聊' }
      : NAV_ITEMS[0]);

  const primaryLatency = store.overview.latencyMs;

  return (
    <div className={`relative min-h-screen sanctum-canvas text-ink dark:text-surface-lowest ${className}`}>
      <CathedralBackdrop />
      <div className="relative z-10">
      <TopCommandBar
        sectionCode={currentNav.secCode}
        pageLabel={currentNav.label}
        clock={clock}
        latencyMs={primaryLatency}
        botName={store.botName}
        botOnline={store.overview.botOnline}
        userRole={store.userRole}
        darkMode={darkMode}
        onToggleDark={() => {
          setDarkMode((d) => !d);
          store.pushToast(darkMode ? '已切回圣洁蓝白主题' : '已切换深蓝夜间模式');
        }}
        onOpenCommand={() => cmd.setOpen(true)}
        onOpenQr={() => setQrOpen(true)}
        onRefresh={() => {
          void store.runClusterProbe();
        }}
        onOpenMobileMenu={() => setMobileOpen(true)}
      />

      <div className="flex min-h-[calc(100vh-4rem)]">
        <SideNavRail
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((c) => !c)}
          mobileOpen={mobileOpen}
          onCloseMobile={() => setMobileOpen(false)}
          cluster={store.cluster}
          loading={!store.initialLoaded}
        />

        <main className="flex-1 min-w-0 px-4 sm:px-6 lg:px-8 py-6 pb-24 lg:pb-12">
          <div className="max-w-[1440px] mx-auto">
            <Suspense fallback={<RouteFallback />}>
              <Routes>
                <Route path="/" element={<OverviewPage store={store} />} />
                <Route path="/qingyi" element={<QingyiPage store={store} />} />
                <Route path="/monitor" element={<MonitorPage store={store} />} />
                <Route path="/persona" element={<PersonaPage store={store} />} />
                <Route path="/memory" element={<MemoryPage store={store} />} />
                <Route path="/emojis" element={<EmojisPage store={store} />} />
                <Route path="/models" element={<ModelsPage store={store} />} />
                <Route path="/style" element={<StylePage store={store} />} />
                <Route path="/advanced" element={<AdvancedPage store={store} />} />
                <Route path="/visits" element={<VisitsPage />} />
                <Route path="/training" element={<TrainingPage store={store} />} />
                <Route path="/deployment" element={<DeploymentPage store={store} />} />
                <Route path="/chat" element={<DirectChatPage store={store} />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </div>
        </main>
      </div>

      <MobileBottomNav onOpenMore={() => setMobileOpen(true)} />

      <CommandPaletteModal
        open={cmd.open}
        query={cmd.query}
        activeIndex={cmd.activeIndex}
        items={cmd.filtered}
        onChangeQuery={cmd.setQuery}
        onHoverIndex={cmd.setActiveIndex}
        onSelect={(item) => {
          handleSelectCommand(item);
          cmd.setOpen(false);
          cmd.setQuery('');
        }}
        onClose={() => cmd.setOpen(false)}
      />

      <QrLoginModal
        open={qrOpen}
        onClose={() => setQrOpen(false)}
        backendLive={store.backendLive}
        onRefreshNotify={(msg) => store.pushToast(msg, 'ok')}
      />

      <ToastStack toasts={store.toasts} />
      </div>
    </div>
  );
};

export interface AppProps {
  readonly className?: string;
}

export const App: React.FC<AppProps> = ({ className }) => {
  const boot = getBootConfig();
  let basename = boot.basePath || '/';

  if (typeof window !== 'undefined' && boot.production && basename !== '/') {
    const p = window.location.pathname;
    if (p === '/admin' || p === '/admin/') {
      window.history.replaceState(null, '', `${basename}${window.location.search}${window.location.hash}`);
    } else if (p !== basename && !p.startsWith(`${basename}/`)) {
      basename = '/';
    }
  }

  return (
    <BrowserRouter basename={basename}>
      <ConsoleShell className={className} />
    </BrowserRouter>
  );
};

export default App;
