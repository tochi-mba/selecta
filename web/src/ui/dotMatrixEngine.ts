/** The dot matrix's engine: a field of small dots on a 2D canvas, two lanes of them shaped like two
 * songs (the one going out above, the one coming in below), a light that can follow a playhead,
 * rings that answer a press or the pointer, and a crossfade from one lane to the other.
 *
 * The rules it keeps (ADR-0477 rules 4, 5 and 8, the comfort ladder):
 * - It never moves on its own. A frame is drawn only to answer something: a pulse, a ripple, a
 *   crossfade still settling, or a playhead it was asked to follow. With none of those it draws the
 *   frame it was asked for and stops.
 * - No frame is asked for while it is off screen, while the page is hidden, or under Still,
 *   reduced motion or low power. Under those three it draws one still frame and nothing after it;
 *   pulses, ripples and crossfades asked for then are dropped, not queued.
 * - It never touches audio. A caller that follows music hands it numbers it already has.
 *
 * The drawing itself (`Painter`) is separate so a test can count frames without a canvas.
 * The component around it is `ui/DotMatrix.tsx`. */

export type DotTone = 'rest' | 'warm' | 'lit';
export type DotTones = Readonly<Record<DotTone, string>>;

/** Two lanes of heights from 0 to 1, read left to right: the song going out and the one coming in. */
export type DotLanes = { out: readonly number[]; in: readonly number[] };

/** One dot, in canvas pixels, with its tone and how strongly it is lit (0 to 1). */
export type Dot = { x: number; y: number; tone: DotTone; alpha: number };

/** Draws one frame of dots. `ui/DotMatrix.tsx` paints a canvas; a test counts. */
export type Painter = { draw(dots: readonly Dot[], width: number, height: number): void };

/** The frame clock, so a test can count every frame asked for. */
export type FrameClock = { request(run: (time: number) => void): number; cancel(id: number): void; now(): number };

/** What the person and the page allow right now. */
export type DotGate = { onScreen: boolean; pageVisible: boolean; still: boolean };

/** What a caller can ask of the matrix. Every call is an answer to something real: a press, a
 * playhead, a measured blend point. None of them starts a loop that outlives its reason. */
export type DotMatrixDriver = {
  /** One ring from a point (shares of the width and height, 0 to 1) that fades out by itself. */
  pulse(at?: { x?: number; y?: number; strength?: number }): void;
  /** Read a playhead (0 to 1, or null for none) on every frame while on screen. A number holds the
   * light still at that place (paused music) with no frames after it; null takes the light away. */
  follow(read: (() => number | null) | number | null): void;
  /** How far the crossfade from the outgoing lane to the incoming one has gone, 0 to 1. */
  crossfade(share: number): void;
};

/** Dot spacing and size in CSS pixels. */
export const PITCH = 12;
/** The most dots one frame draws, whatever the size: the spacing grows past it. */
export const MOST_DOTS = 9000;
export const PULSE_MS = 900;
export const RIPPLE_MS = 600;
/** At most this many rings at once; the oldest goes first. */
export const MOST_RINGS = 8;
/** The crossfade eases toward its target by this share of the gap a frame. */
const EASE = 0.18;
const SETTLED = 0.002;
const RADIUS: Record<DotTone, number> = { rest: 1.1, warm: 1.4, lit: 1.7 };
/** Where each lane sits (share of the height) and how tall it may grow either side of that line. */
const OUT_LINE = 0.3;
const IN_LINE = 0.7;
const LANE_REACH = 0.17;

export { RADIUS as DOT_RADIUS };

type Ring = { x: number; y: number; born: number; life: number; strength: number; reach: number };

const clamp = (value: number, low = 0, high = 1) => Math.min(high, Math.max(low, value));

/** A lane's height at a share of the width, between its two nearest samples. */
function heightAt(lane: readonly number[], share: number): number {
  if (!lane.length) return 0;
  const place = clamp(share) * (lane.length - 1);
  const low = Math.floor(place);
  const high = Math.min(lane.length - 1, low + 1);
  return clamp(lane[low] + (lane[high] - lane[low]) * (place - low));
}

/** Heights that never change between visits (no random numbers), for a lane with nothing measured. */
export function steadyLane(count: number, seed: number): number[] {
  return Array.from({ length: count }, (_, index) => {
    const wave = Math.abs(Math.sin(index * 0.83 + seed) * Math.cos(index * 0.31 + seed * 2));
    return Number((0.18 + wave * 0.82).toFixed(3));
  });
}

export const STEADY_LANES: DotLanes = { out: steadyLane(46, 0.4), in: steadyLane(46, 2.1) };

/** The browser's own frame clock. */
export function browserClock(): FrameClock {
  return {
    request: (run) => window.requestAnimationFrame(run),
    cancel: (id) => window.cancelAnimationFrame(id),
    now: () => performance.now(),
  };
}

export type DotMatrix = DotMatrixDriver & {
  /** A small ring under the pointer or a finger, in CSS pixels from the top left. */
  ripple(x: number, y: number): void;
  setGate(next: Partial<DotGate>): void;
  setLanes(lanes: DotLanes | null): void;
  /** The drawing's size in CSS pixels and the device's pixel ratio. */
  resize(width: number, height: number, ratio?: number): void;
  /** The theme or forced colours changed: draw again once, as allowed. */
  repaint(): void;
  /** Whether a frame is asked for now (for tests and the component's own checks). */
  waiting(): boolean;
  /** Re-enable drawing after a React StrictMode cleanup/remount cycle. */
  mount(): void;
  dispose(): void;
};

export function createDotMatrix(painter: () => Painter | null, clock: FrameClock = browserClock(), options: { restShare?: number } = {}): DotMatrix {
  const rest = clamp(options.restShare ?? 0.5);
  let gate: DotGate = { onScreen: true, pageVisible: true, still: false };
  let lanes: DotLanes | null = STEADY_LANES;
  let width = 0;
  let height = 0;
  let ratio = 1;
  let frame: number | null = null;
  // the still frame needs drawing again (a resize, a theme change, coming back on screen)
  let stale = true;
  let rings: Ring[] = [];
  let reader: (() => number | null) | null = null;
  // what the reader said last: a playhead that is not there asks for no further frames
  let lastHead: number | null = null;
  let held: number | null = null;
  let target = rest;
  let shown = rest;
  let disposed = false;

  const allowed = () => !disposed && gate.onScreen && gate.pageVisible && width > 0 && height > 0;
  const moving = () => allowed() && !gate.still;

  const cancel = () => {
    if (frame !== null) clock.cancel(frame);
    frame = null;
  };

  const pitch = () => Math.max(PITCH, Math.sqrt((width * height) / MOST_DOTS));

  function dots(now: number, still: boolean): Dot[] {
    const step = pitch();
    const cols = Math.max(1, Math.floor(width / step));
    const rows = Math.max(1, Math.floor(height / step));
    const padX = (width - (cols - 1) * step) / 2;
    const padY = (height - (rows - 1) * step) / 2;
    const share = still ? rest : shown;
    const head = still ? null : reader ? reader() : held;
    if (!still) lastHead = head;
    const outLevel = 1 - share * 0.75;
    const inLevel = 0.25 + share * 0.75;
    const live = still ? [] : rings.filter((ring) => now - ring.born < ring.life);
    const out: Dot[] = [];
    for (let col = 0; col < cols; col += 1) {
      const x = padX + col * step;
      const across = cols === 1 ? 0.5 : col / (cols - 1);
      const outReach = lanes ? heightAt(lanes.out, across) * LANE_REACH : 0;
      const inReach = lanes ? heightAt(lanes.in, across) * LANE_REACH : 0;
      // the light under the playhead: strongest on its column, gone two columns away
      const near = head === null ? 0 : clamp(1 - Math.abs(across - clamp(head)) * (cols - 1) / 2);
      for (let row = 0; row < rows; row += 1) {
        const y = padY + row * step;
        const down = rows === 1 ? 0.5 : row / (rows - 1);
        let tone: DotTone = 'rest';
        let alpha = 0.55;
        if (lanes && Math.abs(down - OUT_LINE) <= outReach) {
          tone = 'warm';
          alpha = 0.35 + 0.6 * outLevel;
        } else if (lanes && Math.abs(down - IN_LINE) <= inReach) {
          tone = 'lit';
          alpha = 0.2 + 0.75 * inLevel;
        }
        if (near > 0) {
          tone = tone === 'rest' ? 'warm' : 'lit';
          alpha = Math.max(alpha, tone === 'lit' ? 0.6 + 0.4 * near : 0.35 + 0.4 * near);
        }
        for (const ring of live) {
          const age = (now - ring.born) / ring.life;
          const radius = ring.reach * (1 - (1 - age) ** 3);
          const distance = Math.hypot(x - ring.x, y - ring.y);
          const touch = clamp(1 - Math.abs(distance - radius) / (step * 1.5)) * (1 - age) * ring.strength;
          if (touch > 0.15) {
            tone = 'lit';
            alpha = Math.max(alpha, touch);
          }
        }
        const level = Math.round(clamp(alpha) * 8) / 8;
        if (level > 0) out.push({ x: x * ratio, y: y * ratio, tone, alpha: level });
      }
    }
    return out;
  }

  const paint = (now: number, still: boolean) => {
    const pen = painter();
    if (!pen) return;
    pen.draw(dots(now, still), width * ratio, height * ratio);
    stale = false;
  };

  const busy = (now: number) => (reader !== null && lastHead !== null) || Math.abs(shown - target) > SETTLED || rings.some((ring) => now - ring.born < ring.life);

  const tick = (time: number) => {
    frame = null;
    if (!moving()) return;
    const now = Number.isFinite(time) ? time : clock.now();
    shown += (target - shown) * EASE;
    if (Math.abs(shown - target) <= SETTLED) shown = target;
    rings = rings.filter((ring) => now - ring.born < ring.life);
    paint(now, false);
    // a reader may have asked for a frame itself (a crossfade set while following): never two
    if (busy(now) && frame === null) frame = clock.request(tick);
  };

  /** Draw what is asked for, as far as the page and the person allow. */
  const wake = () => {
    if (!allowed()) {
      cancel();
      return;
    }
    if (gate.still) {
      cancel();
      if (stale) paint(clock.now(), true);
      return;
    }
    if (frame === null) frame = clock.request(tick);
  };

  const ring = (x: number, y: number, life: number, strength: number, reach: number) => {
    if (!moving()) return;
    rings = [...rings, { x, y, born: clock.now(), life, strength: clamp(strength), reach }].slice(-MOST_RINGS);
    wake();
  };

  return {
    pulse(at = {}) {
      const x = clamp(at.x ?? 0.5) * width;
      const y = clamp(at.y ?? 0.5) * height;
      ring(x, y, PULSE_MS, at.strength ?? 1, Math.hypot(width, height) * 0.6);
    },
    ripple(x, y) {
      ring(x, y, RIPPLE_MS, 0.7, pitch() * 6);
    },
    follow(read) {
      reader = typeof read === 'function' ? read : null;
      held = typeof read === 'number' && Number.isFinite(read) ? clamp(read) : null;
      lastHead = null;
      // under Still the still frame never shows a playhead, so there is nothing to draw again
      if (gate.still) return;
      wake();
    },
    crossfade(share) {
      if (!Number.isFinite(share)) return;
      target = clamp(share);
      // under Still the drawing stays as it is: one still frame, nothing that steps along
      if (gate.still) return;
      wake();
    },
    setGate(next) {
      const was = gate;
      gate = { ...gate, ...next };
      if (gate.still && !was.still) {
        // nothing carries over into stillness: no rings, and the crossfade rests where it rests
        rings = [];
        shown = target;
        stale = true;
      }
      if ((gate.onScreen && !was.onScreen) || (gate.pageVisible && !was.pageVisible) || (!gate.still && was.still)) stale = true;
      wake();
    },
    setLanes(next) {
      lanes = next;
      stale = true;
      wake();
    },
    resize(nextWidth, nextHeight, nextRatio = 1) {
      width = Math.max(0, nextWidth);
      height = Math.max(0, nextHeight);
      ratio = clamp(nextRatio || 1, 1, 2);
      stale = true;
      wake();
    },
    repaint() {
      stale = true;
      wake();
    },
    waiting: () => frame !== null,
    mount() {
      disposed = false;
      stale = true;
      wake();
    },
    dispose() {
      disposed = true;
      cancel();
      rings = [];
    },
  };
}
