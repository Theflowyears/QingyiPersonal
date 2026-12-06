import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Shield } from 'lucide-react';
import { BRAND_META } from '../data/mockData';
import { CathedralBackdrop, EditorialTag, SacredRoseHalo } from '../components/SanctumDecor';

export interface LoginPageProps {
  readonly onNotify: (msg: string) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ onNotify }) => {
  const navigate = useNavigate();
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('••••••••');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onNotify(`欢迎回到圣域控制台，${username || '管理员'}`);
    navigate('/');
  };

  return (
    <div className="relative min-h-screen grid grid-cols-1 lg:grid-cols-12 sanctum-canvas overflow-hidden">
      <CathedralBackdrop />

      {/* Left Sacred Laterano Cathedral Monolith Poster */}
      <section className="relative z-10 lg:col-span-7 overflow-hidden klein-monolith text-on-primary p-8 sm:p-14 flex flex-col justify-between min-h-[340px]">
        <img
          src={`${import.meta.env.BASE_URL}art/login-cathedral-monolith.webp`}
          srcSet={`${import.meta.env.BASE_URL}art/login-cathedral-monolith-m.webp 720w, ${import.meta.env.BASE_URL}art/login-cathedral-monolith.webp 896w`}
          sizes="(max-width: 1024px) 100vw, 58vw"
          alt=""
          aria-hidden="true"
          decoding="async"
          fetchPriority="high"
          className="pointer-events-none select-none absolute inset-0 w-full h-full object-cover object-center z-0"
        />
        {/* Clean legibility scrim: keeps upper cathedral arches & halo radiant while grounding bottom-left white typography */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-gradient-to-tr from-[#052366]/95 via-[#0c3da8]/45 via-55% to-[#052366]/25 z-0"
        />
        <div className="pointer-events-none select-none absolute -right-14 top-1/2 -translate-y-1/2 w-[380px] h-[380px] opacity-35 text-on-primary z-0">
          <SacredRoseHalo className="text-on-primary" />
        </div>

        <div className="relative z-10 flex items-center justify-between font-mono text-[11px] tracking-[0.22em] text-on-primary/90">
          <span>SYS // AUTH GATEWAY</span>
          <span>LATERANO VI · SANCTUM</span>
        </div>

        <div className="relative z-10 my-10">
          <div className="font-serif italic text-4xl sm:text-5xl text-on-primary/95 leading-none drop-shadow-sm">
            {BRAND_META.latinTitle}
          </div>
          <h1 className="text-5xl sm:text-7xl font-bold tracking-tight mt-2 drop-shadow-sm">
            {BRAND_META.name}
          </h1>
          <p className="font-mono text-xs tracking-[0.16em] text-on-primary/90 mt-4">
            [ {BRAND_META.code} · MULTIMODAL CONTINUUM CONSOLE ]
          </p>
        </div>

        <div className="relative z-10 flex items-center justify-between font-mono text-[11px] text-on-primary/85">
          <span>QUORUM 3/3 · END-TO-END SESSION VERIFICATION</span>
          <span className="hidden sm:inline">✦✦✦✦✦✦</span>
        </div>
      </section>

      {/* Right Frosted Gallery Login Form over Cathedral Curves */}
      <main className="relative z-10 lg:col-span-5 flex items-center justify-center p-6 sm:p-12">
        <form
          onSubmit={handleSubmit}
          className="w-full max-w-md sanctum-glass border border-primary/20 dark:border-outline/40 rounded-md shadow-sanctum-lg p-8 chamfer-card space-y-5 relative"
        >
          <span
            aria-hidden="true"
            className="pointer-events-none absolute top-0 left-0 w-3 h-3 border-t-2 border-l-2 border-primary"
          />
          <div>
            <EditorialTag label="ACCESS // VERIFY" accent="crimson" />
            <h2 className="text-2xl font-bold text-ink dark:text-surface-lowest mt-3">
              登录控制台
            </h2>
            <p className="text-xs text-ink-secondary dark:text-outline-soft mt-1">
              使用管理员或只读观察员账号进入清漪圣域中枢。
            </p>
          </div>

          <label className="block">
            <span className="block font-mono text-[10.5px] font-semibold tracking-wider text-ink-muted mb-1.5">
              ACCOUNT · 账号
            </span>
            <input
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian text-sm text-ink dark:text-surface-lowest focus:outline-none focus:border-primary"
            />
          </label>

          <label className="block">
            <span className="block font-mono text-[10.5px] font-semibold tracking-wider text-ink-muted mb-1.5">
              PASSPHRASE · 密码
            </span>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-sm border border-primary/20 dark:border-outline/40 bg-surface-lowest/85 dark:bg-obsidian text-sm text-ink dark:text-surface-lowest focus:outline-none focus:border-primary"
            />
          </label>

          <button
            type="submit"
            className="w-full inline-flex items-center justify-center gap-2 py-2.5 rounded-sm klein-monolith text-on-primary text-sm font-bold hover:brightness-105 shadow-monolith transition-all"
          >
            <Shield className="w-4 h-4" />
            <span>进入控制台</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </form>
      </main>
    </div>
  );
};
