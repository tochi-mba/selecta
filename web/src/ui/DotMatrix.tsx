import { Ref, RefObject, useEffect, useImperativeHandle, useRef } from 'react';
import { createDotMatrix, DOT_RADIUS, type Dot, type DotLanes, type DotMatrix as Engine, type DotMatrixDriver, type DotTones, type FrameClock, type Painter } from './dotMatrixEngine';
import { useReducedMotion } from './useReducedMotion';
import './dotMatrix.css';

/** A field of small dots in the theme's own colours, for a page that wants music drawn as light
 * (ui/dotMatrixEngine.ts says the rules it keeps). Decoration only: it is hidden from screen readers, and
 * whatever it shows is said in words beside it by the page that uses it.
 *
 * Its colours are read from the stylesheet when it draws (`--dot-rest`, `--dot-warm`, `--dot-lit` on
 * `.dot-matrix`, ui/dotMatrix.css), so Light, Dark and a theme switch repaint it; with the computer's
 * forced colours on, every dot is the system's text colour. The pointer, or a finger, leaves a small
 * ring where it moves or lands; that is the one thing it does by itself, and only in answer.
 *
 * A caller drives it through `driver` (pulse once, follow a playhead, crossfade the two lanes). It
 * asks for no frame while off screen, while the page is hidden, or under Still, reduced motion or
 * low power, where it draws one still frame instead. It never plays or pauses sound. */

/** Ripples are spaced at least this far apart in time, so a fast pointer leaves a trail, not a smear. */
const RIPPLE_EVERY_MS = 90;

function readTones(element: Element): DotTones {
  const style = getComputedStyle(element);
  const forced = window.matchMedia?.('(forced-colors: active)').matches ?? false;
  const text = style.color;
  if (forced) return { rest: text, warm: text, lit: text };
  const token = (name: string) => style.getPropertyValue(name).trim() || text;
  return { rest: token('--dot-rest'), warm: token('--dot-warm'), lit: token('--dot-lit') };
}

/** Paints dots on a canvas, batched by tone and strength so a frame is a few dozen fills. */
function canvasPainter(canvas: HTMLCanvasElement, tones: () => DotTones): Painter | null {
  let pen: CanvasRenderingContext2D | null = null;
  try { pen = canvas.getContext('2d'); } catch { pen = null; }
  if (!pen) return null;
  const context = pen;
  return {
    draw(dots: readonly Dot[], width: number, height: number) {
      const w = Math.round(width);
      const h = Math.round(height);
      if (canvas.width !== w) canvas.width = w;
      if (canvas.height !== h) canvas.height = h;
      const ratio = canvas.clientWidth > 0 ? w / canvas.clientWidth : 1;
      context.clearRect(0, 0, w, h);
      const colour = tones();
      const batches = new Map<string, Dot[]>();
      for (const dot of dots) {
        const key = `${dot.tone}:${dot.alpha}`;
        const batch = batches.get(key);
        if (batch) batch.push(dot);
        else batches.set(key, [dot]);
      }
      for (const [key, batch] of batches) {
        const tone = batch[0].tone;
        const radius = DOT_RADIUS[tone] * ratio;
        context.globalAlpha = Number(key.split(':')[1]);
        context.fillStyle = colour[tone];
        context.beginPath();
        for (const dot of batch) {
          context.moveTo(dot.x + radius, dot.y);
          context.arc(dot.x, dot.y, radius, 0, Math.PI * 2);
        }
        context.fill();
      }
      context.globalAlpha = 1;
    },
  };
}

export function DotMatrix({ className, lanes, restShare, pointer, driver, clock }: {
  className?: string;
  /** The two lanes' heights; null draws an even field with no lanes. */
  lanes?: DotLanes | null;
  /** Where the crossfade rests in the still frame, 0 (the outgoing lane) to 1. */
  restShare?: number;
  /** The element whose pointer and touches leave ripples; the matrix's own parent when not given,
   * since the matrix lets every press through to what is drawn over it. */
  pointer?: RefObject<HTMLElement | null>;
  driver?: Ref<DotMatrixDriver>;
  /** For tests: the frame clock. */
  clock?: FrameClock;
}) {
  const host = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const still = useReducedMotion();
  const tones = useRef<DotTones | null>(null);
  const painter = useRef<Painter | null>(null);
  const engine = useRef<Engine | null>(null);
  if (!engine.current) {
    engine.current = createDotMatrix(() => {
      const element = canvas.current;
      if (!element) return null;
      painter.current ??= canvasPainter(element, () => (tones.current ??= readTones(element)));
      return painter.current;
    }, clock, { restShare });
  }
  const matrix = engine.current;

  useImperativeHandle(driver, () => ({
    pulse: (at) => matrix.pulse(at),
    follow: (read) => matrix.follow(read),
    crossfade: (share) => matrix.crossfade(share),
  }), [matrix]);

  // with no way to know whether it can be seen, it never moves: one still frame
  const blind = typeof IntersectionObserver === 'undefined';
  useEffect(() => { matrix.setGate({ still: still || blind }); }, [matrix, still, blind]);
  useEffect(() => { if (lanes !== undefined) matrix.setLanes(lanes); }, [matrix, lanes]);
  useEffect(() => {
    matrix.mount();
    return () => matrix.dispose();
  }, [matrix]);

  // on screen, the page shown, and the drawing's size
  useEffect(() => {
    const element = host.current;
    if (!element) return undefined;
    // off screen until the observer says otherwise, so not even the first frame is asked for early
    let seen: IntersectionObserver | null = null;
    if (typeof IntersectionObserver === 'undefined') {
      matrix.setGate({ onScreen: true });
    } else {
      matrix.setGate({ onScreen: false });
      seen = new IntersectionObserver(([entry]) => matrix.setGate({ onScreen: entry?.isIntersecting ?? false }));
      seen.observe(element);
    }
    const pageShown = () => matrix.setGate({ pageVisible: document.visibilityState !== 'hidden' });
    pageShown();
    document.addEventListener('visibilitychange', pageShown);
    const measure = (width: number, height: number) => matrix.resize(width, height, window.devicePixelRatio || 1);
    let sizes: ResizeObserver | null = null;
    if (typeof ResizeObserver === 'undefined') {
      const box = element.getBoundingClientRect();
      measure(box.width, box.height);
    } else {
      sizes = new ResizeObserver(([entry]) => { if (entry) measure(entry.contentRect.width, entry.contentRect.height); });
      sizes.observe(element);
    }
    return () => {
      document.removeEventListener('visibilitychange', pageShown);
      sizes?.disconnect();
      seen?.disconnect();
    };
  }, [matrix]);

  // a theme switch, the system's light or dark, or forced colours: read the colours again
  useEffect(() => {
    const again = () => { tones.current = null; matrix.repaint(); };
    const themes = new MutationObserver(again);
    themes.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    const queries = ['(prefers-color-scheme: dark)', '(forced-colors: active)'].map((query) => window.matchMedia?.(query)).filter((query): query is MediaQueryList => Boolean(query));
    for (const query of queries) query.addEventListener?.('change', again);
    return () => {
      themes.disconnect();
      for (const query of queries) query.removeEventListener?.('change', again);
    };
  }, [matrix]);

  // the pointer, or a finger landing, leaves a small ring
  useEffect(() => {
    const target = pointer?.current ?? host.current?.parentElement ?? null;
    const element = host.current;
    if (!target || !element) return undefined;
    let last = 0;
    const touched = (event: PointerEvent) => {
      if (event.type === 'pointermove' && event.pointerType === 'touch') return;
      const now = performance.now();
      if (event.type === 'pointermove' && now - last < RIPPLE_EVERY_MS) return;
      last = now;
      const box = element.getBoundingClientRect();
      const x = event.clientX - box.left;
      const y = event.clientY - box.top;
      if (x < 0 || y < 0 || x > box.width || y > box.height) return;
      matrix.ripple(x, y);
    };
    target.addEventListener('pointermove', touched);
    target.addEventListener('pointerdown', touched);
    return () => {
      target.removeEventListener('pointermove', touched);
      target.removeEventListener('pointerdown', touched);
    };
  }, [matrix, pointer]);

  return (
    <div ref={host} className={className ? `dot-matrix ${className}` : 'dot-matrix'} aria-hidden="true" data-still={still ? '' : undefined}>
      <canvas ref={canvas} />
    </div>
  );
}
