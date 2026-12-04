/** Whether this device renders transitions fast enough to have them ready in time (engine audit
 * D10), measured the way stems/gate.ts measures stem splitting, from the device's own work.
 *
 * Every take the render worker finishes is timed: seconds of rendering per second of clip. The last
 * RENDER_SPEED_SAMPLES of them are kept on this device (never sent anywhere) for 30 days, for this
 * renderer only. Their median is the device's speed. A seam's loop renders up to about ten takes
 * (five options, each with a second take, then the fallback) inside SEAM_BUDGET_MS, so a device
 * slower than RENDER_MAX_SECONDS_PER_CLIP_SECOND stops promising clips: the studio makes none and
 * every transition plays live, with this reason said once on the seam record. A device not
 * measured yet makes its first seams, which measure it.
 *
 * `expectedMs` is how long one take of a clip should take here, padded, so a seam whose wait is
 * shorter than one take is not started for nothing. */

import type { KeyValueStore } from '../stems/gate';

export const RENDER_SPEED_IMPLEMENTATION = 'render-speed-v1';
/** Seconds of rendering per second of clip this device must beat: ten 30 s takes then fit in
 * about 105 s of the seam's 120 s. */
export const RENDER_MAX_SECONDS_PER_CLIP_SECOND = 0.35;
export const RENDER_SPEED_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;
/** Takes kept for the median. */
export const RENDER_SPEED_SAMPLES = 8;
/** Takes needed before a slow median turns the studio off: one slow take is not a slow device. */
export const RENDER_SPEED_MIN_SAMPLES = 3;
/** One take's expected time is padded by this much, for a busy moment. */
export const RENDER_SPEED_PADDING = 1.5;
export const SLOW_RENDER_REASON = 'this device renders transitions too slowly to have them ready in time, so they play live';

const KEY = (renderer: string) => `selecta.render.speed.${renderer}`;

export type RenderSpeed = { implementation: typeof RENDER_SPEED_IMPLEMENTATION; renderer: string; measuredAt: number; samples: number[] };
export type RenderSpeedState = { supported: true; secondsPerClipSecond: number | null } | { supported: false; reason: string };

function defaultStore(): KeyValueStore | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

const median = (values: readonly number[]): number => {
  const sorted = [...values].sort((one, two) => one - two);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
};

/** What a kept measurement says about this device and renderer now. */
export function renderSpeedState(speed: RenderSpeed | null | undefined, renderer: string, now = Date.now()): RenderSpeedState {
  if (!speed || speed.implementation !== RENDER_SPEED_IMPLEMENTATION || speed.renderer !== renderer
      || !Number.isFinite(speed.measuredAt) || speed.measuredAt > now || now - speed.measuredAt > RENDER_SPEED_MAX_AGE_MS) {
    return { supported: true, secondsPerClipSecond: null };
  }
  const samples = speed.samples.filter((one) => Number.isFinite(one) && one > 0);
  if (!samples.length) return { supported: true, secondsPerClipSecond: null };
  const speedNow = median(samples);
  if (samples.length >= RENDER_SPEED_MIN_SAMPLES && speedNow > RENDER_MAX_SECONDS_PER_CLIP_SECOND) return { supported: false, reason: SLOW_RENDER_REASON };
  return { supported: true, secondsPerClipSecond: speedNow };
}

/** This device's render speed for one renderer, kept in local storage. */
export class RenderSpeedGate {
  private speed: RenderSpeed | null;

  constructor(private readonly renderer: string, private readonly store: KeyValueStore | null = defaultStore(), private readonly now: () => number = () => Date.now()) {
    let kept: RenderSpeed | null = null;
    try {
      const raw = store?.getItem(KEY(renderer));
      kept = raw ? (JSON.parse(raw) as RenderSpeed) : null;
    } catch {
      kept = null;
    }
    this.speed = kept && Array.isArray(kept.samples) ? kept : null;
  }

  state(): RenderSpeedState {
    return renderSpeedState(this.speed, this.renderer, this.now());
  }

  /** Why this device makes no clips, or null. */
  refusal(): string | null {
    const state = this.state();
    return state.supported ? null : state.reason;
  }

  /** One finished take: `clipSeconds` of clip rendered in `tookMs`. */
  record(clipSeconds: number, tookMs: number): void {
    if (!(clipSeconds > 0) || !(tookMs >= 0) || !Number.isFinite(tookMs)) return;
    const kept = this.speed;
    const fresh = !!kept && kept.implementation === RENDER_SPEED_IMPLEMENTATION && kept.renderer === this.renderer
      && this.now() - kept.measuredAt <= RENDER_SPEED_MAX_AGE_MS;
    const samples = [...(fresh && kept ? kept.samples : []), tookMs / 1000 / clipSeconds].slice(-RENDER_SPEED_SAMPLES);
    this.speed = { implementation: RENDER_SPEED_IMPLEMENTATION, renderer: this.renderer, measuredAt: this.now(), samples };
    try {
      this.store?.setItem(KEY(this.renderer), JSON.stringify(this.speed));
    } catch {
      // kept for this visit only
    }
  }

  /** How long one take of a `clipSeconds` clip should take here, padded; null when unmeasured. */
  expectedMs(clipSeconds: number): number | null {
    const state = this.state();
    if (!state.supported || state.secondsPerClipSecond === null) return null;
    return state.secondsPerClipSecond * clipSeconds * 1000 * RENDER_SPEED_PADDING;
  }
}
