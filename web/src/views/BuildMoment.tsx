// The build moment & Mix Arc visualizer:
// 1. Auto-reveal right after Make a Mix builds a new mix: Listen opens with the real planned song
//    chain rising along its energy contour, cubic Bezier transition arcs styled by move type
//    (stem braid, wordplay shimmer + quoted phrase, sharp cut, harmonic blend, or planning dashed),
//    a traveling luminous spark igniting each cover tile in sequence, a calm hold to admire the
//    journey, and a FLIP zoom carrying Song 1 directly into ListenHero's cover art.
// 2. Interactive on-demand "Mix arc" view on Listen: stays open so listeners can hover/focus any
//    arc to see its move, BPM/key bridge, or click any song node to jump straight to that track.
import { CSSProperties, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { MixItem } from '../api';
import { feelCalm, feelOn } from '../feel/root';
import { Icon } from '../ui/Icon';
import { CoverArt } from './CoverArt';

/** Max songs shown on wide screens; compact phones cap at 5 so titles stay crisp. */
const MOST_WIDE = 8;
const MOST_NARROW = 5;
/** Auto-reveal timing budgets (ms) — enough time for every arc to finish drawing + admire + FLIP out. */
export const MAX_MS = 3200;
const FRESH_MS = 4500;
const GRACE_MS = 400;
const EXIT_MS = 420;
const HOLD_MS = 1050;
const NODE_STAGGER_MS = 95;
const ARC_STAGGER_MS = 165;
const ARC_DRAW_MS = 420;

export type ArcMoveKind = 'stem' | 'wordplay' | 'cut' | 'blend' | 'planning';

export function classifyArcMove(item: MixItem): { kind: ArcMoveKind; label: string; phrase?: string } {
  const seam = item.seam;
  if (!seam) return { kind: 'planning', label: 'Blending next' };
  const primary = `${seam.state.style ?? ''} ${seam.state.label ?? ''}`.trim();
  const raw = (primary || (seam.settings.move ?? '')).toLowerCase();
  const label = seam.state.label || seam.settings.move || 'Smooth blend';
  if (seam.state.status !== 'ready' && !seam.state.style && (!seam.settings.move || seam.settings.move === 'auto')) {
    return { kind: 'planning', label: seam.state.status === 'rendering' ? 'Rendering transition' : 'Planning transition' };
  }
  if (raw.includes('word') || raw.includes('lyric') || seam.settings.phrase) {
    return { kind: 'wordplay', label: seam.state.label || 'Word hand-off', phrase: seam.settings.phrase };
  }
  if (raw.includes('cut') || raw.includes('drop') || raw.includes('slam') || raw.includes('hard')) {
    return { kind: 'cut', label: seam.state.label || 'Cut on one' };
  }
  if (raw.includes('stem') || raw.includes('intertwin') || raw.includes('vocal') || raw.includes('drum') || raw.includes('bass')) {
    return { kind: 'stem', label: seam.state.label || 'Stem blend' };
  }
  return { kind: 'blend', label };
}

type BuiltSnapshot = { seq: number; items: MixItem[]; at: number };
let built: BuiltSnapshot | null = null;
let seqCounter = 0;
const listeners = new Set<(snap: BuiltSnapshot) => void>();

/** Called by Make a Mix the moment the server returns a built mix, before navigating to Listen. */
export function announceBuilt(items: readonly MixItem[]) {
  if (!feelOn('moments') || feelCalm() || !items.length) {
    built = null;
    return;
  }
  built = { seq: ++seqCounter, items: items.slice(0, MOST_WIDE), at: performance.now() };
  for (const fn of listeners) fn(built);
}

function takeFresh(): BuiltSnapshot | null {
  if (!built || performance.now() - built.at > FRESH_MS) return null;
  return built;
}

type NodePoint = { x: number; y: number; energy: number };
type ArcSpec = {
  index: number;
  kind: ArcMoveKind;
  label: string;
  phrase?: string;
  path: string;
  braidPath?: string;
  apexX: number;
  apexY: number;
  delayMs: number;
  from: MixItem;
  to: MixItem;
};

function computeGeometry(items: readonly MixItem[], width: number, height: number): { nodes: NodePoint[]; arcs: ArcSpec[] } {
  const count = items.length;
  if (!count) return { nodes: [], arcs: [] };
  const padX = Math.max(36, Math.min(58, width * 0.08));
  const usableW = Math.max(120, width - padX * 2);
  const energies = items.map((item, idx) => (typeof item.energy === 'number' && Number.isFinite(item.energy)
    ? Math.max(0, Math.min(1, item.energy))
    : 0.35 + 0.35 * Math.sin((idx / Math.max(1, count - 1)) * Math.PI)));
  const minE = Math.min(...energies);
  const maxE = Math.max(...energies);
  const spanE = maxE - minE > 0.05 ? maxE - minE : 1;
  const baseLine = height * 0.72;
  const liftBand = Math.min(34, height * 0.22);

  const nodes: NodePoint[] = items.map((_item, idx) => {
    const x = count === 1 ? width / 2 : padX + (usableW * idx) / (count - 1);
    const norm = maxE - minE > 0.05 ? (energies[idx] - minE) / spanE : energies[idx];
    const y = baseLine - norm * liftBand;
    return { x, y, energy: norm };
  });

  const arcs: ArcSpec[] = [];
  for (let i = 1; i < count; i += 1) {
    const a = nodes[i - 1];
    const b = nodes[i];
    const move = classifyArcMove(items[i]);
    const dx = b.x - a.x;
    const midX = (a.x + b.x) / 2;
    const archLift = Math.max(34, Math.min(68, dx * 0.48)) + (move.kind === 'stem' ? 8 : move.kind === 'wordplay' ? 12 : 0);
    const topY = Math.max(16, Math.min(a.y, b.y) - archLift);
    let path: string;
    let braidPath: string | undefined;
    if (move.kind === 'cut') {
      const stepY = Math.max(20, Math.min(a.y, b.y) - Math.min(40, dx * 0.32));
      path = `M ${a.x.toFixed(1)} ${(a.y - 20).toFixed(1)} L ${(a.x + dx * 0.26).toFixed(1)} ${stepY.toFixed(1)} L ${(b.x - dx * 0.26).toFixed(1)} ${stepY.toFixed(1)} L ${b.x.toFixed(1)} ${(b.y - 20).toFixed(1)}`;
    } else {
      const c1x = a.x + dx * 0.26;
      const c2x = b.x - dx * 0.26;
      path = `M ${a.x.toFixed(1)} ${(a.y - 20).toFixed(1)} C ${c1x.toFixed(1)} ${topY.toFixed(1)}, ${c2x.toFixed(1)} ${topY.toFixed(1)}, ${b.x.toFixed(1)} ${(b.y - 20).toFixed(1)}`;
      if (move.kind === 'stem') {
        const altY = Math.max(12, topY - 10);
        braidPath = `M ${a.x.toFixed(1)} ${(a.y - 20).toFixed(1)} C ${(a.x + dx * 0.36).toFixed(1)} ${(topY + 12).toFixed(1)}, ${(b.x - dx * 0.36).toFixed(1)} ${altY.toFixed(1)}, ${b.x.toFixed(1)} ${(b.y - 20).toFixed(1)}`;
      }
    }
    arcs.push({
      index: i,
      kind: move.kind,
      label: move.label,
      phrase: move.phrase,
      path,
      braidPath,
      apexX: midX,
      apexY: topY + 6,
      delayMs: 140 + (i - 1) * ARC_STAGGER_MS,
      from: items[i - 1],
      to: items[i],
    });
  }
  return { nodes, arcs };
}

export function BuildMoment({ mix, currentIndex, open = false, onClose, onJumpToSong, heroRef }: {
  mix?: readonly MixItem[];
  currentIndex?: number;
  /** True when the listener explicitly opened the interactive "Mix arc" view on Listen. */
  open?: boolean;
  onClose?: () => void;
  onJumpToSong?: (index: number) => void;
  heroRef?: { current: HTMLElement | null };
}) {
  const [autoSnap, setAutoSnap] = useState<BuiltSnapshot | null>(() => (feelOn('moments') && !feelCalm() ? takeFresh() : null));
  const [phase, setPhase] = useState<'active' | 'exiting'>('active');
  const [hoveredArc, setHoveredArc] = useState<number | null>(null);
  const [size, setSize] = useState({ width: 640, height: 172 });
  const stageRef = useRef<HTMLDivElement>(null);
  const firstTileRef = useRef<HTMLElement | null>(null);
  const autoOpenedAt = useRef(0);

  // Subscribe so rebuilding a mix while ListenHero is already mounted replays the animation!
  useEffect(() => {
    const onNew = (snap: BuiltSnapshot) => {
      if (!feelOn('moments') || feelCalm()) return;
      built = null;
      setPhase('active');
      autoOpenedAt.current = performance.now();
      setAutoSnap(snap);
    };
    listeners.add(onNew);
    return () => { listeners.delete(onNew); };
  }, []);

  // Consume initial snapshot once mounted
  useEffect(() => {
    if (autoSnap) {
      built = null;
      autoOpenedAt.current = performance.now();
    }
  }, [autoSnap?.seq]);

  const interactive = open && Boolean(mix?.length);
  const activeItems = useMemo(() => {
    const cap = size.width < 520 ? MOST_NARROW : MOST_WIDE;
    if (interactive && mix) return mix.slice(0, cap);
    if (autoSnap) return autoSnap.items.slice(0, cap);
    return null;
  }, [interactive, mix, autoSnap, size.width]);

  // Measure real pixel box so SVG arcs keep true circular/Bezier aspect ratio at every viewport
  useLayoutEffect(() => {
    const el = stageRef.current;
    if (!el || !activeItems) return undefined;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 40) setSize({ width: Math.round(rect.width), height: rect.width < 520 ? 156 : 178 });
    };
    update();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [Boolean(activeItems)]);

  // FLIP Song 1 directly into ListenHero's .cover-art during exit!
  const triggerExit = useRef(() => {});
  triggerExit.current = () => {
    if (phase === 'exiting') return;
    setPhase('exiting');
    const tile = firstTileRef.current;
    const heroCover = heroRef?.current?.querySelector<HTMLElement>(':scope > .cover-art');
    if (tile && heroCover && feelOn('motion') && !feelCalm() && typeof tile.animate === 'function') {
      const from = tile.getBoundingClientRect();
      const to = heroCover.getBoundingClientRect();
      if (from.width > 0 && to.width > 0) {
        const dx = to.left + to.width / 2 - (from.left + from.width / 2);
        const dy = to.top + to.height / 2 - (from.top + from.height / 2);
        const sx = to.width / from.width;
        const sy = to.height / from.height;
        try {
          tile.animate(
            [{ transform: 'none', opacity: 1 }, { transform: `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px) scale(${sx.toFixed(3)}, ${sy.toFixed(3)})`, opacity: 0.15 }],
            { duration: EXIT_MS, easing: 'cubic-bezier(0.22, 1, 0.36, 1)', fill: 'forwards' },
          );
        } catch { /* fallback to CSS exit */ }
      }
    }
    window.setTimeout(() => {
      setAutoSnap(null);
      setPhase('active');
    }, EXIT_MS);
  };

  // Auto-reveal timing: build every arc fully, hold briefly so the user can enjoy the chain, then FLIP out
  useEffect(() => {
    if (!autoSnap || interactive) return undefined;
    const arcCount = Math.max(1, Math.min(autoSnap.items.length, MOST_WIDE) - 1);
    const buildEnd = 140 + (arcCount - 1) * ARC_STAGGER_MS + ARC_DRAW_MS;
    const startExitAt = Math.min(MAX_MS - EXIT_MS, buildEnd + HOLD_MS);
    const timer = window.setTimeout(() => triggerExit.current(), startExitAt);
    const dismissOnKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') triggerExit.current();
    };
    const dismissOnPointer = () => {
      if (performance.now() - autoOpenedAt.current < GRACE_MS) return;
      triggerExit.current();
    };
    window.addEventListener('keydown', dismissOnKey, { passive: true });
    window.addEventListener('pointerdown', dismissOnPointer, { capture: true, passive: true });
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', dismissOnKey);
      window.removeEventListener('pointerdown', dismissOnPointer, { capture: true });
    };
  }, [autoSnap?.seq, interactive]);

  // Escape closes interactive mode cleanly
  useEffect(() => {
    if (!interactive || !onClose) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [interactive, onClose]);

  const { nodes, arcs } = useMemo(
    () => (activeItems ? computeGeometry(activeItems, size.width, size.height) : { nodes: [], arcs: [] }),
    [activeItems, size.width, size.height],
  );

  if (!activeItems) return null;

  const moving = feelOn('motion') && !feelCalm();
  const focusedArc = hoveredArc !== null ? arcs.find((a) => a.index === hoveredArc) ?? null : null;
  const hiddenCount = (interactive && mix ? mix.length : autoSnap?.items.length ?? 0) - activeItems.length;

  return (
    <div
      ref={stageRef}
      className={`build-moment${interactive ? ' is-interactive' : ''}${phase === 'exiting' ? ' is-exiting' : ''}`}
      role={interactive ? 'region' : undefined}
      aria-label={interactive ? 'Mix arc and upcoming transitions' : undefined}
      aria-hidden={interactive ? undefined : 'true'}
      style={{ '--count': activeItems.length } as CSSProperties}
    >
      <div className="build-moment-head">
        <span className="build-moment-eyebrow">
          {focusedArc
            ? `${focusedArc.label}${focusedArc.phrase ? ` · “${focusedArc.phrase}”` : ''} (${focusedArc.from.title} → ${focusedArc.to.title})`
            : interactive
              ? `Mix journey · ${activeItems.length}${hiddenCount > 0 ? `+${hiddenCount}` : ''} songs`
              : `Your mix is woven · ${activeItems.length} songs`}
        </span>
        {interactive ? (
          <button type="button" className="icon-button build-moment-close" aria-label="Close mix arc" onClick={onClose}>
            <Icon name="close" size="toolbar" />
          </button>
        ) : (
          <button type="button" className="quiet build-moment-skip" onClick={() => triggerExit.current()}>
            Skip
          </button>
        )}
      </div>

      <div className="build-moment-stage" style={{ blockSize: `${size.height}px` }}>
        <svg className="build-moment-arcs" viewBox={`0 0 ${size.width} ${size.height}`} focusable="false" aria-hidden="true">
          <defs>
            <linearGradient id="bm-arc-blend" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" style={{ stopColor: 'var(--playing)', stopOpacity: 0.72 }} />
              <stop offset="50%" style={{ stopColor: 'var(--playing)', stopOpacity: 1 }} />
              <stop offset="100%" style={{ stopColor: 'var(--request)', stopOpacity: 0.92 }} />
            </linearGradient>
            <filter id="bm-spark-glow" x="-60%" y="-60%" width="220%" height="220%">
              <feGaussianBlur stdDeviation="2.5" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          {arcs.map((arc) => {
            const highlighted = hoveredArc === arc.index;
            return (
              <g
                key={arc.index}
                className={`bm-arc bm-arc-${arc.kind}${highlighted ? ' is-active' : ''}`}
                style={{ '--arc-delay': `${arc.delayMs}ms`, '--arc-dur': `${ARC_DRAW_MS}ms` } as CSSProperties}
                onMouseEnter={interactive ? () => setHoveredArc(arc.index) : undefined}
                onMouseLeave={interactive ? () => setHoveredArc(null) : undefined}
              >
                <path className="bm-arc-glow" d={arc.path} pathLength={1} />
                <path className="bm-arc-stroke" d={arc.path} pathLength={1} />
                {arc.braidPath && <path className="bm-arc-braid" d={arc.braidPath} pathLength={1} />}
                {moving && (
                  <circle className="bm-spark" r="3.2" filter="url(#bm-spark-glow)">
                    <animateMotion
                      dur={`${ARC_DRAW_MS}ms`}
                      begin={`${arc.delayMs}ms`}
                      fill="freeze"
                      path={arc.path}
                      keyPoints="0;1"
                      keyTimes="0;1"
                      calcMode="spline"
                      keySplines="0.22 1 0.36 1"
                    />
                  </circle>
                )}
              </g>
            );
          })}
        </svg>

        {arcs.map((arc) => (arc.phrase || hoveredArc === arc.index ? (
          <span
            key={`pill-${arc.index}`}
            className={`bm-arc-pill bm-arc-pill-${arc.kind}`}
            style={{ left: `${arc.apexX}px`, top: `${Math.max(4, arc.apexY - 12)}px`, '--arc-delay': `${arc.delayMs + 180}ms` } as CSSProperties}
          >
            {arc.phrase ? `“${arc.phrase}”` : arc.label}
          </span>
        ) : null))}

        {activeItems.map((item, index) => {
          const pt = nodes[index];
          if (!pt) return null;
          const isCurrent = interactive && currentIndex === index;
          const igniteDelay = index === 0 ? 0 : 140 + (index - 1) * ARC_STAGGER_MS + ARC_DRAW_MS - 60;
          const nodeStyle = {
            left: `${pt.x}px`,
            top: `${pt.y}px`,
            '--i': index,
            '--node-delay': `${index * NODE_STAGGER_MS}ms`,
            '--ignite-delay': `${igniteDelay}ms`,
          } as CSSProperties;
          const inner = (
            <>
              <span
                className="build-moment-cover"
                ref={index === 0 ? (el) => { firstTileRef.current = el; } : undefined}
              >
                <CoverArt seed={item.song_id} songId={item.song_id} size="small" />
              </span>
              <span className="build-moment-title">{item.title}</span>
            </>
          );
          if (interactive && onJumpToSong) {
            return (
              <button
                key={`${index}-${item.song_id}`}
                type="button"
                className={`build-moment-node${isCurrent ? ' is-current' : ''}`}
                style={nodeStyle}
                aria-current={isCurrent ? 'true' : undefined}
                aria-label={`Jump to song ${index + 1}: ${item.title} by ${item.artist}`}
                onMouseEnter={() => setHoveredArc(index > 0 ? index : 1)}
                onMouseLeave={() => setHoveredArc(null)}
                onFocus={() => setHoveredArc(index > 0 ? index : 1)}
                onBlur={() => setHoveredArc(null)}
                onClick={() => { onJumpToSong(index); onClose?.(); }}
              >
                {inner}
              </button>
            );
          }
          return (
            <span
              key={`${index}-${item.song_id}`}
              className={`build-moment-node${index === 0 ? ' is-lead' : ''}`}
              style={nodeStyle}
            >
              {inner}
            </span>
          );
        })}
      </div>
    </div>
  );
}
