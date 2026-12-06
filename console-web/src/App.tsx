import React, { useCallback, useEffect, useState } from 'react';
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
import { QingyiPage } from './pages/QingyiPage';
import { MonitorPage } from './pages/MonitorPage';
import { PersonaPage } from './pages/PersonaPage';
import { MemoryPage } from './pages/MemoryPage';
import { EmojisPage } from './pages/EmojisPage';
import { ModelsPage } from './pages/ModelsPage';
import { StylePage } from './pages/StylePage';
import { AdvancedPage } from './pages/AdvancedPage';
import { VisitsPage } from './pages/VisitsPage';
import { TrainingPage } from './pages/TrainingPage';
import { LoginPage } from './pages/LoginPage';
import { DeploymentPage } from './pages/DeploymentPage';
import { DirectChatPage } from './pages/DirectChatPage';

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
  }, [location.pathname]);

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
        <LoginPage onNotify={(msg) => store.pushToast(msg, 'ok')} />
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

  const primaryLatency = store.nodes[0]?.latencyMs ?? 18;
  const onlineCount = store.nodes.filter((n) => n.status === 'online').length;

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
          store.runClusterProbe();
        }}
        onOpenMobileMenu={() => setMobileOpen(true)}
      />

      <div className="flex min-h-[calc(100vh-4rem)]">
        <SideNavRail
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((c) => !c)}
          mobileOpen={mobileOpen}
          onCloseMobile={() => setMobileOpen(false)}
          onlineCount={onlineCount}
          totalNodes={store.nodes.length}
        />

        <main className="flex-1 min-w-0 px-4 sm:px-6 lg:px-8 py-6 pb-24 lg:pb-12">
          <div className="max-w-[1440px] mx-auto">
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
