import React from 'react';

export interface SanctumDecorProps {
  readonly className?: string;
}

/**
 * Full-viewport Sacred Cathedral Backdrop + Interwoven Orbital Blueprint Curves
 * Directly inspired by Arknights 6th PV reference frames:
 * - Frame 1 (00:14): Klein-blue vertical edge ribbon, sweeping intersecting tilted orbital ellipses,
 *   plumb lines with target reticles, radial ray fan, and delicate blue-line dove silhouettes with index numbers.
 * - Frame 3 & 4 (00:54 / NEW OPERATORS): Radiating perspective lines with tiny square coordinate nodes & iridescent light flare.
 * Strictly z-0 pointer-events-none select-none so foreground UI remains 100% crisp and unobstructed.
 */
export const CathedralBackdrop: React.FC<SanctumDecorProps> = ({ className = '' }) => {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none select-none fixed inset-0 z-0 overflow-hidden ${className}`}
    >
      {/* Layer 1: Custom AI-generated Luminous Laterano Cathedral Painting (responsive WebP) */}
      <img
        src={`${import.meta.env.BASE_URL}art/sanctum-cathedral-bg.webp`}
        srcSet={`${import.meta.env.BASE_URL}art/sanctum-cathedral-bg-m.webp 800w, ${import.meta.env.BASE_URL}art/sanctum-cathedral-bg.webp 1376w`}
        sizes="100vw"
        alt=""
        decoding="async"
        loading="lazy"
        fetchPriority="low"
        className="w-full h-full object-cover opacity-[0.42] dark:opacity-[0.14] scale-[1.01] transition-opacity duration-500"
      />

      {/* Layer 2: Luminous Sky-White Veil + Iridescent Prism Light */}
      <div className="absolute inset-0 bg-gradient-to-b from-surface-lowest/55 via-background/60 to-background/82 dark:from-obsidian/80 dark:via-obsidian/86 dark:to-obsidian/94" />
      <div className="absolute inset-0 prism-flare opacity-80 dark:opacity-25" />

      {/* Layer 3: Precision Interwoven Curves, Orbital Ellipses, Perspective Rays & Dove Blueprints */}
      <svg
        viewBox="0 0 1600 960"
        preserveAspectRatio="xMidYMid slice"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="absolute inset-0 w-full h-full text-primary dark:text-secondary-bright"
      >
        {/* Left Klein-Blue vertical framing ribbon (PV Frame 1 motif) */}
        <rect x="0" y="0" width="6" height="960" fill="currentColor" fillOpacity="0.45" />
        <rect x="0" y="210" width="6" height="22" fill="#ffffff" fillOpacity="0.9" />
        <rect x="0" y="540" width="6" height="14" fill="#ffffff" fillOpacity="0.9" />

        {/* Sweeping Intersecting Tilted Orbital Ellipses (Curve Aesthetics!) */}
        <g stroke="currentColor" strokeOpacity="0.22" strokeWidth="1.05">
          <ellipse cx="420" cy="420" rx="280" ry="520" transform="rotate(24 420 420)" />
          <ellipse cx="560" cy="460" rx="240" ry="490" transform="rotate(29 560 460)" strokeDasharray="6 6" strokeOpacity="0.16" />
          <ellipse cx="1220" cy="360" rx="340" ry="210" transform="rotate(-18 1220 360)" />
          <ellipse cx="1280" cy="430" rx="260" ry="150" transform="rotate(-28 1280 430)" strokeOpacity="0.16" />
          <circle cx="1160" cy="480" r="195" strokeOpacity="0.18" />
        </g>

        {/* Graceful Intertwining Cubic Bezier Ribbon Curves across the entire viewport */}
        <g stroke="currentColor" fill="none">
          <path
            d="M -60 660 C 260 440, 560 810, 920 490 S 1380 180, 1680 310"
            strokeWidth="1.2"
            strokeOpacity="0.24"
          />
          <path
            d="M -40 710 C 300 470, 610 835, 960 515 S 1410 215, 1690 345"
            strokeWidth="0.85"
            strokeDasharray="10 6"
            strokeOpacity="0.2"
            className="animate-curve-drift"
          />
          <path
            d="M 120 -40 C 340 240, 740 160, 1040 430 S 1420 780, 1660 620"
            strokeWidth="0.95"
            strokeOpacity="0.16"
          />
        </g>

        {/* Perspective Radiating Ray Fan (PV Frame 3 & 4 motif) */}
        <g stroke="currentColor" strokeOpacity="0.16" strokeWidth="0.8">
          <line x1="1420" y1="760" x2="1120" y2="120" />
          <line x1="1420" y1="760" x2="1220" y2="90" />
          <line x1="1420" y1="760" x2="1320" y2="70" />
          <line x1="1420" y1="760" x2="1420" y2="60" />
          <line x1="1420" y1="760" x2="1520" y2="85" />
          <line x1="1420" y1="760" x2="1620" y2="140" />
          {/* Tiny square nodes along rays */}
          <rect x="1268" y="438" width="4" height="4" fill="currentColor" fillOpacity="0.35" />
          <rect x="1352" y="324" width="4" height="4" fill="currentColor" fillOpacity="0.35" />
          <rect x="1456" y="410" width="4" height="4" fill="currentColor" fillOpacity="0.35" />
        </g>

        {/* Plumb Lines + Concentric Target Reticles (PV Frame 1 bottom-left detail) */}
        <g stroke="currentColor" strokeOpacity="0.26" strokeWidth="0.9">
          <line x1="590" y1="220" x2="590" y2="740" />
          <circle cx="590" cy="740" r="14" />
          <circle cx="590" cy="740" r="2.2" fill="currentColor" />
          <path d="M 380 230 H 404 M 392 218 V 242" strokeWidth="1" strokeOpacity="0.34" />
          <path d="M 1110 210 H 1134 M 1122 198 V 222" strokeWidth="1" strokeOpacity="0.34" />
        </g>

        {/* Minimalist Blueprint Dove Silhouettes with Index Numbers (PV Frame 1 signature) */}
        <g stroke="currentColor" strokeOpacity="0.28" strokeWidth="1.05" fill="currentColor" fillOpacity="0.035">
          <g transform="translate(1180 120) scale(0.9)">
            <path d="M0 32 C18 22, 34 8, 52 0 C44 18, 42 30, 56 38 C76 28, 96 24, 118 28 C94 38, 78 46, 62 52 C42 62, 22 60, 4 50 C14 44, 14 36, 0 32 Z" />
            <text x="48" y="40" fontSize="9" fontFamily="JetBrains Mono, monospace" fill="currentColor" fillOpacity="0.55" stroke="none">14</text>
          </g>
          <g transform="translate(1310 170) scale(0.72) rotate(-8)">
            <path d="M0 32 C18 22, 34 8, 52 0 C44 18, 42 30, 56 38 C76 28, 96 24, 118 28 C94 38, 78 46, 62 52 C42 62, 22 60, 4 50 C14 44, 14 36, 0 32 Z" />
            <text x="48" y="40" fontSize="10" fontFamily="JetBrains Mono, monospace" fill="currentColor" fillOpacity="0.55" stroke="none">37</text>
          </g>
          <g transform="translate(260 720) scale(0.85) rotate(6)">
            <path d="M0 32 C18 22, 34 8, 52 0 C44 18, 42 30, 56 38 C76 28, 96 24, 118 28 C94 38, 78 46, 62 52 C42 62, 22 60, 4 50 C14 44, 14 36, 0 32 Z" />
            <text x="48" y="40" fontSize="9" fontFamily="JetBrains Mono, monospace" fill="currentColor" fillOpacity="0.55" stroke="none">22</text>
          </g>
        </g>
      </svg>
    </div>
  );
};

/**
 * Hero Stage Sacred Curves & Rose-Window Halo Overlay
 * Combines intersecting elliptical arcs, radial leader callouts, and concentric rose-window geometry.
 */
export const SacredRoseHalo: React.FC<SanctumDecorProps> = ({ className = '' }) => {
  return (
    <div aria-hidden="true" className={`pointer-events-none select-none ${className}`}>
      <svg
        viewBox="0 0 420 340"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="w-full h-full text-primary dark:text-secondary-bright"
      >
        {/* Intersecting sweeping ellipses (Curve Aesthetics) */}
        <g stroke="currentColor" strokeOpacity="0.34" strokeWidth="1">
          <ellipse cx="240" cy="170" rx="165" ry="74" transform="rotate(-24 240 170)" />
          <ellipse cx="240" cy="170" rx="158" ry="62" transform="rotate(26 240 170)" strokeDasharray="5 5" strokeOpacity="0.28" />
          <path d="M 40 285 C 140 245, 210 70, 395 45" strokeOpacity="0.3" strokeWidth="1.1" />
          <path d="M 85 315 C 195 255, 255 110, 410 95" strokeOpacity="0.2" strokeDasharray="4 6" />
        </g>

        {/* Concentric Rose Window Halo */}
        <g className="origin-[240px_170px] animate-halo-slow">
          <circle cx="240" cy="170" r="124" stroke="currentColor" strokeWidth="0.9" strokeOpacity="0.32" />
          <circle cx="240" cy="170" r="110" stroke="currentColor" strokeWidth="0.8" strokeDasharray="2 6" strokeOpacity="0.4" />
          <polygon
            points="240,56 320,170 240,284 160,170"
            stroke="currentColor"
            strokeWidth="0.85"
            strokeOpacity="0.26"
          />
          <polygon
            points="154,120 240,70 326,120 326,220 240,270 154,220"
            stroke="currentColor"
            strokeWidth="0.8"
            strokeOpacity="0.22"
          />
        </g>

        <g className="origin-[240px_170px] animate-halo-rev">
          <circle cx="240" cy="170" r="76" stroke="currentColor" strokeWidth="1.25" strokeDasharray="22 8 4 8" strokeOpacity="0.5" />
          <circle cx="240" cy="170" r="44" stroke="currentColor" strokeWidth="0.95" strokeOpacity="0.38" />
          <path
            d="M240 112 L247 163 L298 170 L247 177 L240 228 L233 177 L182 170 L233 163 Z"
            stroke="currentColor"
            strokeWidth="0.95"
            fill="currentColor"
            fillOpacity="0.08"
          />
        </g>

        {/* Radial Callouts + Plumb Reticle */}
        <g stroke="currentColor" strokeWidth="0.85" strokeOpacity="0.46" fill="currentColor">
          <line x1="316" y1="98" x2="366" y2="54" />
          <circle cx="316" cy="98" r="2.5" />
          <text x="371" y="57" fontSize="9.5" fontFamily="JetBrains Mono, monospace" opacity="0.78">01</text>

          <line x1="342" y1="170" x2="386" y2="170" />
          <circle cx="342" cy="170" r="2.5" />
          <text x="390" y="173" fontSize="9.5" fontFamily="JetBrains Mono, monospace" opacity="0.78">06</text>

          <line x1="308" y1="248" x2="358" y2="288" />
          <circle cx="308" cy="248" r="2.5" />
          <text x="363" y="292" fontSize="9.5" fontFamily="JetBrains Mono, monospace" opacity="0.78">12</text>

          <line x1="142" y1="238" x2="142" y2="306" strokeOpacity="0.3" />
          <circle cx="142" cy="306" r="6" fill="none" strokeOpacity="0.4" />
          <circle cx="142" cy="306" r="1.6" />
        </g>
      </svg>
    </div>
  );
};

export interface SacredHexBadgeProps {
  readonly code: string;
  readonly active?: boolean;
  readonly className?: string;
}

/** Laterano Floating Hexagonal Prism Emblem (inspired by PV Frame 5 colonnade hexagons) */
export const SacredHexBadge: React.FC<SacredHexBadgeProps> = ({
  code,
  active = false,
  className = '',
}) => {
  return (
    <div className={`relative inline-flex items-center justify-center w-11 h-11 shrink-0 ${className}`}>
      <svg viewBox="0 0 48 48" className="w-full h-full" fill="none">
        <polygon
          points="24,2 44,13.5 44,34.5 24,46 4,34.5 4,13.5"
          className={
            active
              ? 'fill-primary stroke-primary-bright'
              : 'fill-surface-lowest/90 dark:fill-obsidian stroke-primary/45'
          }
          strokeWidth="1.4"
        />
        <polygon
          points="24,6.5 40,15.8 40,32.2 24,41.5 8,32.2 8,15.8"
          className={active ? 'stroke-on-primary/45' : 'stroke-primary/25'}
          strokeWidth="0.9"
          strokeDasharray="3 2"
        />
        <line
          x1="24"
          y1="2"
          x2="24"
          y2="46"
          className={active ? 'stroke-on-primary/20' : 'stroke-primary/15'}
          strokeWidth="0.7"
        />
      </svg>
      <span
        className={`absolute font-mono text-[9.5px] font-bold tracking-wider ${
          active ? 'text-on-primary' : 'text-primary dark:text-secondary-bright'
        }`}
      >
        {code}
      </span>
    </div>
  );
};

export interface EditorialTagProps {
  readonly label: string;
  readonly accent?: 'primary' | 'crimson' | 'emerald';
  readonly className?: string;
}

/** Razor-sharp Obsidian editorial micro-badge tipped with a signature punctuation bar (PV 01:02 motif) */
export const EditorialTag: React.FC<EditorialTagProps> = ({
  label,
  accent = 'crimson',
  className = '',
}) => {
  const accentBg =
    accent === 'crimson'
      ? 'bg-crimson'
      : accent === 'emerald'
      ? 'bg-emerald'
      : 'bg-primary-bright';

  return (
    <span
      className={`inline-flex items-center gap-2 bg-obsidian text-on-primary dark:bg-surface-lowest dark:text-obsidian font-mono text-[10px] font-semibold tracking-[0.16em] uppercase px-2.5 py-1 rounded-sm whitespace-nowrap shrink-0 shadow-sm ${className}`}
    >
      <span className={`w-1.5 h-2.5 ${accentBg} shrink-0`} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
};

export interface SectionHeaderProps {
  readonly index: string;
  readonly title: string;
  readonly enCode: string;
  readonly right?: React.ReactNode;
  readonly className?: string;
}

export const SectionHeader: React.FC<SectionHeaderProps> = ({
  index,
  title,
  enCode,
  right,
  className = '',
}) => {
  return (
    <div className={`flex flex-wrap items-center justify-between gap-3 mb-4 ${className}`}>
      <div className="flex items-center gap-2.5 min-w-0">
        <span className="inline-flex items-center justify-center w-6 h-6 rounded-sm bg-obsidian text-on-primary dark:bg-primary font-mono text-[10px] font-bold shrink-0">
          {index}
        </span>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h2 className="text-[15px] font-bold tracking-tight text-ink dark:text-surface-lowest truncate">
              {title}
            </h2>
            <span className="hidden sm:inline-block font-mono text-[10px] tracking-[0.18em] text-primary/75 dark:text-secondary-bright/80 uppercase whitespace-nowrap">
              // {enCode}
            </span>
          </div>
        </div>
        <span
          aria-hidden="true"
          className="hidden md:block w-14 h-px bg-gradient-to-r from-primary/50 to-transparent"
        />
      </div>
      {right ? <div className="flex items-center gap-2 shrink-0">{right}</div> : null}
    </div>
  );
};

export interface ChamferCardProps {
  readonly children: React.ReactNode;
  readonly className?: string;
  readonly chamfer?: boolean;
  readonly crosshair?: boolean;
  readonly curveAccent?: boolean;
}

/**
 * Luminous Frosted Glass Architectural Card with corner registration brackets & subtle orbital curve motif
 */
export const ChamferCard: React.FC<ChamferCardProps> = ({
  children,
  className = '',
  chamfer = false,
  crosshair = false,
  curveAccent = false,
}) => {
  return (
    <div
      className={`relative sanctum-glass border border-primary/15 dark:border-outline/30 rounded-md transition-all ${
        chamfer ? 'chamfer-card' : ''
      } ${className}`}
    >
      {/* Top hairline cerulean prism accent */}
      <span
        aria-hidden="true"
        className="pointer-events-none absolute top-0 left-4 right-8 h-[1.5px] bg-gradient-to-r from-primary/50 via-secondary-bright/40 to-transparent"
      />

      {/* Precision L-brackets on top-left & bottom-right */}
      {crosshair ? (
        <>
          <span
            aria-hidden="true"
            className="pointer-events-none select-none absolute top-0 left-0 w-2.5 h-2.5 border-t-2 border-l-2 border-primary/55"
          />
          <span
            aria-hidden="true"
            className="pointer-events-none select-none absolute bottom-0 right-0 w-2.5 h-2.5 border-b-2 border-r-2 border-primary/45"
          />
        </>
      ) : null}

      {/* Optional subtle curved arc watermark in top-right */}
      {curveAccent ? (
        <svg
          aria-hidden="true"
          viewBox="0 0 120 80"
          fill="none"
          className="pointer-events-none select-none absolute top-0 right-0 w-28 h-20 text-primary/15"
        >
          <path d="M 10 -10 C 30 45, 78 55, 130 35" stroke="currentColor" strokeWidth="1" />
          <path d="M 28 -10 C 48 35, 88 45, 130 22" stroke="currentColor" strokeWidth="0.8" strokeDasharray="3 4" />
        </svg>
      ) : null}

      {children}
    </div>
  );
};

export type BannerVariant = 'halo' | 'pulse' | 'wings' | 'matrix' | 'archive';

export interface PageBannerProps {
  readonly secCode: string;
  readonly enTitle: string;
  readonly title: string;
  readonly subtitle: string;
  readonly variant?: BannerVariant;
  readonly right?: React.ReactNode;
}

export const PageBanner: React.FC<PageBannerProps> = ({
  secCode,
  enTitle,
  title,
  subtitle,
  variant = 'halo',
  right,
}) => {
  const numPart = secCode.replace(/[^0-9]/g, '') || '01';
  const stripeTone =
    variant === 'wings'
      ? 'from-crimson via-primary to-secondary-bright'
      : variant === 'pulse'
      ? 'from-secondary-bright via-primary to-obsidian'
      : variant === 'matrix'
      ? 'from-obsidian via-primary to-secondary-bright'
      : 'from-primary via-primary-bright to-secondary-bright';

  return (
    <div className="relative overflow-hidden rounded-md sanctum-glass border border-primary/20 dark:border-outline/30 p-5 sm:p-6 mb-6 flex flex-col sm:flex-row sm:items-end justify-between gap-4 shadow-sanctum">
      {/* Left signature vertical graphic stripe */}
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute left-0 top-0 bottom-0 w-1.5 bg-gradient-to-b ${stripeTone} z-10`}
      />

      {/* Oversized faint editorial index numeral watermark */}
      <span
        aria-hidden="true"
        className="pointer-events-none select-none hidden md:block absolute right-5 -bottom-4 font-serif italic font-bold text-[108px] leading-none text-primary/[0.06] dark:text-secondary-bright/[0.08] z-0"
      >
        {numPart}
      </span>

      {/* Differentiated per-module vector motif */}
      <svg
        aria-hidden="true"
        viewBox="0 0 380 140"
        fill="none"
        className="pointer-events-none select-none absolute right-0 top-0 h-full w-80 sm:w-96 text-primary/25 dark:text-secondary-bright/25 z-0"
      >
        {variant === 'halo' && (
          <g>
            <circle cx="290" cy="70" r="62" stroke="currentColor" strokeWidth="1" />
            <circle cx="290" cy="70" r="46" stroke="currentColor" strokeWidth="0.9" strokeDasharray="5 5" />
            <ellipse cx="275" cy="70" rx="120" ry="38" transform="rotate(-16 275 70)" stroke="currentColor" strokeWidth="0.9" />
            <ellipse cx="275" cy="70" rx="115" ry="32" transform="rotate(18 275 70)" stroke="currentColor" strokeWidth="0.7" strokeDasharray="3 4" />
            <path d="M290 22 L294 66 L338 70 L294 74 L290 118 L286 74 L242 70 L286 66 Z" fill="currentColor" fillOpacity="0.12" />
          </g>
        )}
        {variant === 'pulse' && (
          <g>
            <path d="M20 96 C 90 96, 110 34, 175 70 S 265 114, 370 36" stroke="currentColor" strokeWidth="1.4" />
            <path d="M20 74 C 95 40, 145 112, 220 56 S 300 22, 375 88" stroke="currentColor" strokeWidth="0.9" strokeDasharray="5 5" />
            <line x1="175" y1="16" x2="175" y2="124" stroke="currentColor" strokeWidth="0.7" strokeDasharray="2 4" />
            <circle cx="175" cy="70" r="5" fill="currentColor" fillOpacity="0.45" />
            <circle cx="278" cy="72" r="3.5" fill="currentColor" fillOpacity="0.45" />
          </g>
        )}
        {variant === 'wings' && (
          <g>
            <ellipse cx="268" cy="74" rx="132" ry="44" transform="rotate(-14 268 74)" stroke="currentColor" strokeWidth="1" />
            <g transform="translate(220 28) scale(0.95)" stroke="currentColor" strokeWidth="1.15" fill="currentColor" fillOpacity="0.08">
              <path d="M0 32 C18 22, 34 8, 52 0 C44 18, 42 30, 56 38 C76 28, 96 24, 118 28 C94 38, 78 46, 62 52 C42 62, 22 60, 4 50 C14 44, 14 36, 0 32 Z" />
            </g>
            <g transform="translate(150 68) scale(0.62) rotate(-10)" stroke="currentColor" strokeWidth="1.1" fill="currentColor" fillOpacity="0.06">
              <path d="M0 32 C18 22, 34 8, 52 0 C44 18, 42 30, 56 38 C76 28, 96 24, 118 28 C94 38, 78 46, 62 52 C42 62, 22 60, 4 50 C14 44, 14 36, 0 32 Z" />
            </g>
          </g>
        )}
        {variant === 'matrix' && (
          <g>
            <polygon points="280,18 324,44 324,96 280,122 236,96 236,44" stroke="currentColor" strokeWidth="1.1" fill="currentColor" fillOpacity="0.05" />
            <polygon points="210,42 238,58 238,90 210,106 182,90 182,58" stroke="currentColor" strokeWidth="0.9" strokeDasharray="3 3" />
            <polygon points="344,50 368,64 368,92 344,106 320,92 320,64" stroke="currentColor" strokeWidth="0.9" />
            <line x1="120" y1="74" x2="368" y2="74" stroke="currentColor" strokeWidth="0.8" strokeDasharray="4 4" />
            <circle cx="280" cy="70" r="4" fill="currentColor" fillOpacity="0.5" />
          </g>
        )}
        {variant === 'archive' && (
          <g>
            <line x1="160" y1="140" x2="375" y2="12" stroke="currentColor" strokeWidth="0.85" />
            <line x1="210" y1="140" x2="375" y2="38" stroke="currentColor" strokeWidth="0.85" />
            <line x1="260" y1="140" x2="375" y2="66" stroke="currentColor" strokeWidth="0.85" />
            <path d="M120 112 C 190 42, 280 118, 372 34" stroke="currentColor" strokeWidth="1.25" />
            <rect x="266" y="76" width="5" height="5" fill="currentColor" fillOpacity="0.45" />
            <rect x="318" y="48" width="5" height="5" fill="currentColor" fillOpacity="0.45" />
          </g>
        )}
      </svg>

      <div className="relative z-10 min-w-0 pl-2">
        <div className="flex items-center gap-2.5 mb-2 flex-wrap">
          <EditorialTag label={`${secCode} // ${enTitle}`} accent={variant === 'wings' ? 'crimson' : 'primary'} />
          <span className="font-serif italic text-xl font-semibold text-primary dark:text-secondary-bright leading-none">
            {enTitle}
          </span>
        </div>
        <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-ink dark:text-surface-lowest">
          {title}
        </h1>
        <p className="text-sm text-ink-secondary dark:text-outline-soft mt-1.5 max-w-2xl leading-relaxed">
          {subtitle}
        </p>
      </div>
      {right ? <div className="relative z-10 flex items-center gap-2 shrink-0 flex-wrap">{right}</div> : null}
    </div>
  );
};

export interface RadialGaugeProps {
  readonly label: string;
  readonly subLabel: string;
  readonly pct: number;
  readonly tone?: 'primary' | 'secondary' | 'obsidian';
}

/** Precision SVG Radial Arc Gauge for Monitor & Telemetry */
export const RadialGauge: React.FC<RadialGaugeProps> = ({
  label,
  subLabel,
  pct,
  tone = 'primary',
}) => {
  const r = 42;
  const circ = 2 * Math.PI * r;
  const dash = circ * (Math.max(0, Math.min(100, pct)) / 100);
  const strokeCls =
    tone === 'secondary'
      ? 'stroke-secondary-bright'
      : tone === 'obsidian'
      ? 'stroke-obsidian dark:stroke-outline-soft'
      : 'stroke-primary dark:stroke-secondary-bright';

  return (
    <ChamferCard chamfer curveAccent className="p-5 flex items-center gap-4">
      <div className="relative w-24 h-24 shrink-0 flex items-center justify-center">
        <svg viewBox="0 0 100 100" className="w-full h-full -rotate-90" fill="none">
          <circle cx="50" cy="50" r={r} className="stroke-surface-mid dark:stroke-obsidian" strokeWidth="7" />
          <circle cx="50" cy="50" r="33" className="stroke-primary/20" strokeWidth="1" strokeDasharray="2 4" />
          <circle
            cx="50"
            cy="50"
            r={r}
            className={`${strokeCls} transition-all duration-500`}
            strokeWidth="7"
            strokeLinecap="round"
            strokeDasharray={`${dash} ${circ}`}
          />
        </svg>
        <span className="absolute font-mono text-lg font-bold text-ink dark:text-surface-lowest tabular-nums">
          {pct}%
        </span>
      </div>
      <div className="min-w-0">
        <div className="font-mono text-[10px] tracking-[0.14em] text-ink-muted uppercase">
          {subLabel}
        </div>
        <div className="text-base font-bold text-ink dark:text-surface-lowest mt-0.5 truncate">
          {label}
        </div>
        <div className="font-mono text-[11px] text-primary dark:text-secondary-bright mt-1.5">
          {pct < 50 ? 'OPTIMAL · 充裕' : pct < 75 ? 'NOMINAL · 正常' : 'ELEVATED · 偏高'}
        </div>
      </div>
    </ChamferCard>
  );
};

export interface EmotionRadarProps {
  readonly values: readonly { readonly key: string; readonly label: string; readonly pct: number }[];
}

/** 4-Axis Sacred Polar Radar Chart for Emotion Shadow */
export const EmotionRadar: React.FC<EmotionRadarProps> = ({ values }) => {
  const cx = 130;
  const cy = 115;
  const maxR = 76;
  const angles = [-Math.PI / 2, 0, Math.PI / 2, Math.PI];

  const pts = values.slice(0, 4).map((v, i) => {
    const r = (Math.max(12, Math.min(100, v.pct)) / 100) * maxR;
    return {
      x: cx + Math.cos(angles[i]) * r,
      y: cy + Math.sin(angles[i]) * r,
      lx: cx + Math.cos(angles[i]) * (maxR + 22),
      ly: cy + Math.sin(angles[i]) * (maxR + 18),
      key: v.key,
    };
  });

  const poly = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');

  return (
    <div className="flex items-center justify-center p-2">
      <svg viewBox="0 0 260 230" className="w-full max-w-[260px] h-[220px]" fill="none">
        {[0.33, 0.66, 1].map((scale) => (
          <circle
            key={scale}
            cx={cx}
            cy={cy}
            r={maxR * scale}
            className="stroke-primary/20 dark:stroke-secondary-bright/25"
            strokeDasharray={scale === 0.66 ? '4 4' : undefined}
            strokeWidth="1"
          />
        ))}
        <line x1={cx} y1={cy - maxR} x2={cx} y2={cy + maxR} className="stroke-primary/20" strokeWidth="1" />
        <line x1={cx - maxR} y1={cy} x2={cx + maxR} y2={cy} className="stroke-primary/20" strokeWidth="1" />
        <polygon
          points={poly}
          className="fill-primary/20 stroke-primary dark:fill-secondary-bright/25 dark:stroke-secondary-bright"
          strokeWidth="2"
        />
        {pts.map((p) => (
          <g key={p.key}>
            <circle cx={p.x} cy={p.y} r="4" className="fill-primary stroke-surface-lowest dark:fill-secondary-bright" strokeWidth="1.5" />
            <text
              x={p.lx}
              y={p.ly + 3}
              textAnchor="middle"
              className="fill-ink-secondary dark:fill-outline-soft font-mono text-[9.5px] font-bold"
            >
              {p.key}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
};

