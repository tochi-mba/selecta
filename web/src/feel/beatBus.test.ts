import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import type { PlayerLike } from '../playerContract';
import { reloadPrefs, setPrefs } from '../state/prefs';
import { auroraPools, BAR_REST, MUSIC_MOTIONS, registerBeatTarget, resetBeatBus, setBeatGrid, setSongEnergy, startBeatBus, type BeatKind } from './beatBus';
import type { Features } from './musicFeatures';
import { readOutputDelay, resetOutputDelay } from './outputDelay';
import { resetFeel, startFeel } from './root';

/** FL-0477-04, the truth rule (ADR-0477 rule 4): chrome moves only on a measured kick or an
 * analysed beat, only while music plays on a visible tab with the music part on, and never faster
 * than three pulses a second.
 *
 * The analyser and the feature tracker are stood in for: each frame the test says what the tracker
 * measured (a kick, silence, nothing), so what is proven here is the bus's own gating, pacing and
 * animation choices, not the kick detector (musicFeatures has its own tests). */

const fake = vi.hoisted(() => ({
  features: null as Features | null,
  input: true,
}));

vi.mock('./musicFeatures', async (importOriginal) => {
  const real = await importOriginal<typeof import('./musicFeatures')>();
  return {
    ...real,
    createFrameSource: () => ({ read: (now: number) => (fake.input ? { now, db: null, sampleRate: 48000 } : null) }),
    createFeatureTracker: () => ({ update: () => fake.features, reset: () => undefined }),
  };
});

function measured(change: Partial<Features> = {}): Features {
  return {
    silent: false, hits: [], bands: [0.9, 0.2, 0.5, 0.1, 0.7, 0.3], loudness: 0.5,
    gridLocked: false, beatPhase: 0, recentBeats: [],
    ...change,
  } as unknown as Features;
}
const kick = (strength = 0.8) => measured({ hits: [{ at: 0, kind: 'kick', strength, position: 0 }] });

type FakeAnimation = { element: Element; keyframes: Keyframe[]; options: KeyframeAnimationOptions; playState: AnimationPlayState; cancel: () => void };
let animations: FakeAnimation[] = [];
/** Whether a new fake animation keeps running until cancelled, or is over at once. */
let lasting = false;
let pending: FrameRequestCallback | null = null;
let clock = 0;
let player: { state: { phase: string; songTime?: number } };
let stops: (() => void)[] = [];

/** Deliver one animation frame at `at` ms, with the tracker measuring `features`. */
function frame(at: number, features: Features | null = measured()) {
  fake.features = features;
  const run = pending;
  pending = null;
  clock = at;
  run?.(at);
}

function target(kind: BeatKind, bars = false): HTMLElement {
  const element = document.createElement('span');
  if (bars) for (let i = 0; i < 3; i += 1) element.append(document.createElement('i'));
  document.body.append(element);
  return element;
}

const on = (element: Element) => animations.filter((animation) => animation.element === element);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  localStorage.clear();
  reloadPrefs();
  setPrefs({ motion: 'expressive' });
  resetFeel();
  animations = [];
  lasting = false;
  pending = null;
  clock = 1000;
  fake.input = true;
  stops = [startFeel()];
  vi.stubGlobal('requestAnimationFrame', vi.fn((callback: FrameRequestCallback) => { pending = callback; return 1; }));
  vi.stubGlobal('cancelAnimationFrame', vi.fn(() => { pending = null; }));
  vi.spyOn(performance, 'now').mockImplementation(() => clock);
  Element.prototype.animate = function animate(this: Element, keyframes: Keyframe[] | PropertyIndexedKeyframes | null, options?: number | KeyframeAnimationOptions) {
    const made: FakeAnimation = {
      element: this,
      keyframes: keyframes as Keyframe[],
      options: options as KeyframeAnimationOptions,
      playState: lasting ? 'running' : 'finished',
      cancel() { made.playState = 'idle'; },
    };
    animations.push(made);
    return made as unknown as Animation;
  };
  player = { state: { phase: 'playing' } };
});

afterEach(() => {
  for (const stop of stops) stop();
  resetBeatBus();
  resetFeel();
  delete (Element.prototype as Partial<Element>).animate;
  delete (document as { hidden?: boolean }).hidden;
  document.body.replaceChildren();
  vi.useRealTimers();
});

function start() {
  stops.push(startBeatBus(player as unknown as PlayerLike));
}

describe('FL-0477-04 the beat bus only moves on measured music', () => {
  it('a measured kick plays one short animation on each registered target', () => {
    const ring = target('ring');
    const edge = target('edge');
    stops.push(registerBeatTarget(ring, 'ring'), registerBeatTarget(edge, 'edge'));
    start();
    frame(1000, kick());
    expect(on(ring)).toHaveLength(1);
    expect(on(edge)).toHaveLength(1);
    expect(on(ring)[0].options.duration).toBeLessThanOrEqual(MUSIC_MOTIONS.ring.maxMs);
    // a frame without a kick pulses nothing
    frame(1400, measured());
    expect(animations).toHaveLength(2);
  });

  it('the ambient layer drifts sideways with the bass bands and up and down with the mids', () => {
    // the one wash, with the aurora off
    setFlags({ 'app.feel_ambient_aurora': false });
    const layer = document.createElement('div');
    layer.className = 'ambient-layer';
    document.body.append(layer);
    start();
    // sub silent, bass full, both mids full: bass is the louder of sub and bass (bands 0 and 1),
    // mid the louder of the two mids (bands 2 and 3), as the playing bars read them
    frame(1000, measured({ bands: [0, 1, 1, 1, 0, 0], loudness: 0.5 }));
    const phase = 0.045 + 0.5 * 0.14 + 1 * 0.08;
    expect(layer.style.getPropertyValue('--ambient-x')).toBe(`${(Math.sin(phase) * 8).toFixed(2)}vw`);
    expect(layer.style.getPropertyValue('--ambient-y')).toBe(`${(Math.cos(phase * 0.72) * 4).toFixed(2)}vh`);
  });

  it('a layer added for a hand-over drifts on the next write, with the one under it', () => {
    setFlags({ 'app.feel_ambient_aurora': false });
    const base = document.createElement('div');
    base.className = 'ambient-layer';
    document.body.append(base);
    start();
    frame(1000, measured());
    const incoming = document.createElement('div');
    incoming.className = 'ambient-layer';
    document.body.append(incoming);
    frame(1100, measured());
    expect(incoming.style.getPropertyValue('--ambient-x')).not.toBe('');
    expect(incoming.style.getPropertyValue('--ambient-x')).toBe(base.style.getPropertyValue('--ambient-x'));
  });

  it('plays nothing while paused, and asks for no frames', () => {
    player.state.phase = 'paused';
    stops.push(registerBeatTarget(target('ring'), 'ring'));
    start();
    expect(requestAnimationFrame).not.toHaveBeenCalled();
    frame(1000, kick());
    expect(animations).toHaveLength(0);
  });

  it('stops within one frame of a pause and settles a running pulse back to rest', () => {
    lasting = true;
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    start();
    frame(1000, kick());
    expect(on(ring)[0].playState).toBe('running');
    player.state.phase = 'paused';
    frame(1400, kick());
    expect(on(ring)).toHaveLength(1);
    expect(on(ring)[0].playState).toBe('idle');
    expect(pending).toBeNull();
  });

  it('plays nothing while the tab is hidden', () => {
    stops.push(registerBeatTarget(target('ring'), 'ring'));
    start();
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    frame(1000, kick());
    expect(animations).toHaveLength(0);
  });

  it('plays nothing under Still, reduced motion or low power', () => {
    stops.push(registerBeatTarget(target('ring'), 'ring'));
    start();
    setPrefs({ motion: 'still' });
    frame(1000, kick());
    expect(animations).toHaveLength(0);

    setPrefs({ motion: 'expressive' });
    vi.stubGlobal('matchMedia', vi.fn((query: string) => ({ matches: query.includes('reduce'), addEventListener: vi.fn(), removeEventListener: vi.fn() })));
    frame(2000, kick());
    expect(animations).toHaveLength(0);

    vi.unstubAllGlobals();
    vi.stubGlobal('requestAnimationFrame', vi.fn((callback: FrameRequestCallback) => { pending = callback; return 1; }));
    vi.stubGlobal('cancelAnimationFrame', vi.fn(() => { pending = null; }));
    for (const level of ['lite', 'auto']) {
      document.documentElement.dataset.lowPower = level;
      frame(3000, kick());
      expect(animations).toHaveLength(0);
    }
    delete document.documentElement.dataset.lowPower;
  });

  it('asks for no frames at all with nothing registered', () => {
    start();
    expect(requestAnimationFrame).not.toHaveBeenCalled();
    frame(1000, kick());
    expect(animations).toHaveLength(0);
  });

  it('silence pulses nothing, even with a kick in the frame', () => {
    stops.push(registerBeatTarget(target('ring'), 'ring'));
    start();
    for (let at = 1000; at < 3000; at += 100) frame(at, measured({ silent: true, hits: [{ at, kind: 'kick', strength: 1, position: 0 }] }));
    expect(animations).toHaveLength(0);
  });

  it('with nothing to measure and the song clock off, it stays still and looks again only after a long wait', () => {
    setFlags({ 'app.feel_ambient_clock': false });
    fake.input = false;
    stops.push(registerBeatTarget(target('ring'), 'ring'));
    start();
    frame(1000, kick());
    expect(animations).toHaveLength(0);
    expect(pending).toBeNull();
    vi.advanceTimersByTime(499);
    expect(pending).toBeNull();
    vi.advanceTimersByTime(1);
    expect(pending).not.toBeNull();
  });
});

function washLayer(): HTMLElement {
  setFlags({ 'app.feel_ambient_aurora': false });
  const layer = document.createElement('div');
  layer.className = 'ambient-layer';
  document.body.append(layer);
  return layer;
}

describe('app.feel_ambient_clock with nothing to measure, the song clock (T-20261203-e377)', () => {
  it('drifts the layer at the song’s own steady pace while it plays, and pulses nothing without a grid', () => {
    fake.input = false;
    const layer = washLayer();
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    player.state.songTime = 10;
    start();
    frame(1000);
    // the steady level 0.4: bass and mids at 0.4, as the drift reads them
    const phase = 0.045 + 0.4 * 0.14 + 0.4 * 0.08;
    expect(layer.style.getPropertyValue('--ambient-x')).toBe(`${(Math.sin(phase) * (3.5 + 0.4 * 4.5)).toFixed(2)}vw`);
    expect(animations).toHaveLength(0);
    // a song with more energy drifts faster; the next look is one energy write away, not a frame
    setSongEnergy(1);
    expect(pending).toBeNull();
    clock = 1080;
    vi.advanceTimersByTime(80);
    frame(1080);
    const faster = phase + 0.045 + 0.6 * 0.14 + 0.6 * 0.08;
    expect(layer.style.getPropertyValue('--ambient-x')).toBe(`${(Math.sin(faster) * (3.5 + 0.6 * 4.5)).toFixed(2)}vw`);
    expect(animations).toHaveLength(0);
  });

  it('pulses the chrome on each beat of the analysed grid as the clock passes it, a downbeat strongest, never across a seek', () => {
    fake.input = false;
    const ring = target('ring');
    // resting dim, so a downbeat's brighter peak shows against an ordinary beat's
    ring.style.opacity = '0.2';
    stops.push(registerBeatTarget(ring, 'ring'));
    setBeatGrid({ beats: [10.5, 11, 11.5, 12], bars: [10.5, 12.5], sections: [], beatsPerBar: 4 });
    player.state.songTime = 10.4;
    start();
    frame(1000);
    expect(animations).toHaveLength(0);
    player.state.songTime = 10.55;
    frame(1150);
    expect(on(ring)).toHaveLength(1);
    const downbeat = Number(on(ring)[0].keyframes[0].opacity);
    player.state.songTime = 11.05;
    frame(1650);
    expect(on(ring)).toHaveLength(2);
    expect(Number(on(ring)[1].keyframes[0].opacity)).toBeLessThan(downbeat);
    // a seek far ahead passes no beat
    player.state.songTime = 40;
    frame(2400);
    expect(on(ring)).toHaveLength(2);
  });

  it('holds still with the music paused', () => {
    fake.input = false;
    const layer = washLayer();
    player.state = { phase: 'paused', songTime: 10 };
    start();
    expect(requestAnimationFrame).not.toHaveBeenCalled();
    expect(layer.style.getPropertyValue('--ambient-x')).toBe('');
  });
});

/** A layer as feel/hue.ts builds it: three pools, each a wrapper around a disc. */
function auroraLayer(): HTMLElement {
  const layer = document.createElement('div');
  layer.className = 'ambient-layer';
  for (const name of ['low', 'mid', 'high']) {
    const pool = document.createElement('i');
    pool.className = 'ambient-pool';
    pool.dataset.pool = name;
    pool.append(document.createElement('b'));
    layer.append(pool);
  }
  document.body.append(layer);
  return layer;
}
const number = (value: string) => Number.parseFloat(value);

describe('app.feel_ambient_aurora the background pools answer the measured music', () => {
  const quiet = { loudness: 0.5, bands: [0, 0, 0, 0, 0, 0], centroid: 0, sectionPulse: 0, lift: 0 };

  it('the low pool swells and brightens with the bass, the mid pool with the mids, the high pool with the highs', () => {
    const rest = auroraPools(quiet, 0, 1);
    const bass = auroraPools({ ...quiet, bands: [0, 1, 0, 0, 0, 0] }, 0, 1);
    const mids = auroraPools({ ...quiet, bands: [0, 0, 1, 1, 0, 0] }, 0, 1);
    const highs = auroraPools({ ...quiet, bands: [0, 0, 0, 0, 1, 1], centroid: 1 }, 0, 1);
    expect(number(bass['--low-s'])).toBeGreaterThan(number(rest['--low-s']));
    expect(number(bass['--low-o'])).toBeGreaterThan(number(rest['--low-o']));
    expect(bass['--mid-o']).toBe(rest['--mid-o']);
    expect(number(mids['--mid-o'])).toBeGreaterThan(number(rest['--mid-o']));
    expect(number(mids['--mid-s'])).toBeGreaterThan(number(rest['--mid-s']));
    expect(mids['--low-o']).toBe(rest['--low-o']);
    expect(number(highs['--high-o'])).toBeGreaterThan(number(rest['--high-o']));
    expect(highs['--low-o']).toBe(rest['--low-o']);
  });

  it('every pool blooms when a section starts, and reaches further in a build', () => {
    const rest = auroraPools(quiet, 1, 1);
    const section = auroraPools({ ...quiet, sectionPulse: 1 }, 1, 1);
    for (const pool of ['low', 'mid', 'high']) {
      expect(number(section[`--${pool}-o`])).toBeGreaterThan(number(rest[`--${pool}-o`]));
      expect(number(section[`--${pool}-s`])).toBeGreaterThan(number(rest[`--${pool}-s`]));
    }
    const build = auroraPools({ ...quiet, lift: 1 }, 1, 1);
    expect(Math.abs(number(build['--mid-x']))).toBeGreaterThan(Math.abs(number(rest['--mid-x'])));
  });

  it('Subtle keeps every pool nearer its rest, and every strength stays between 0 and 1', () => {
    const loud = { loudness: 1, bands: [1, 1, 1, 1, 1, 1], centroid: 1, sectionPulse: 1, lift: 1 };
    const full = auroraPools(loud, 2, 1);
    const subtle = auroraPools(loud, 2, 0.45);
    expect(Math.abs(number(subtle['--mid-x']))).toBeLessThan(Math.abs(number(full['--mid-x'])));
    expect(number(subtle['--low-s'])).toBeLessThan(number(full['--low-s']));
    for (const values of [full, subtle, auroraPools(quiet, 0, 1)]) {
      for (const pool of ['low', 'mid', 'high']) {
        expect(number(values[`--${pool}-o`])).toBeGreaterThanOrEqual(0);
        expect(number(values[`--${pool}-o`])).toBeLessThanOrEqual(1);
      }
    }
  });

  it('writes the pools on the layer, never the wash, and clears them on a pause', () => {
    const layer = auroraLayer();
    start();
    frame(1000, measured({ bands: [0, 1, 1, 1, 0, 0], loudness: 0.5 }));
    expect(layer.style.getPropertyValue('--low-o')).not.toBe('');
    expect(layer.style.getPropertyValue('--high-x')).toMatch(/vw$/);
    expect(layer.style.getPropertyValue('--ambient-x')).toBe('');
    player.state.phase = 'paused';
    frame(1100, measured());
    expect(layer.style.getPropertyValue('--low-o')).toBe('');
  });

  it('the low pool\'s disc punches on a measured kick, once at a time, and not in Subtle', () => {
    const layer = auroraLayer();
    const disc = layer.querySelector('[data-pool="low"] > b')!;
    lasting = true;
    start();
    frame(1000, kick(1));
    expect(on(disc)).toHaveLength(1);
    expect(on(disc)[0].keyframes[0]).toMatchObject({ transform: 'scale(1.16)' });
    expect(on(disc)[0].options.duration).toBeLessThanOrEqual(300);
    // the other pools only drift
    expect(on(layer.querySelector('[data-pool="mid"] > b')!)).toHaveLength(0);
    // a kick while the punch still runs adds nothing
    frame(1400, kick(1));
    expect(on(disc)).toHaveLength(1);
    // a pause settles it at once
    player.state.phase = 'paused';
    frame(1500, measured());
    expect(on(disc)[0].playState).toBe('idle');
  });

  it('Subtle leaves the pools to drift without a punch', () => {
    setPrefs({ motion: 'subtle' });
    const layer = auroraLayer();
    start();
    frame(1000, kick(1));
    expect(on(layer.querySelector('[data-pool="low"] > b')!)).toHaveLength(0);
    expect(layer.style.getPropertyValue('--low-o')).not.toBe('');
  });
});

describe('FL-0477-04 pacing', () => {
  it('never pulses more than three times a second, however many kicks arrive', () => {
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    start();
    // a kick on every frame for three seconds
    for (let at = 1000; at < 4000; at += 34) frame(at, kick());
    expect(on(ring).length).toBeGreaterThan(0);
    expect(on(ring).length).toBeLessThanOrEqual(9);
  });

  it('a song at 160 BPM pulses on every beat, one above 180 BPM on every other', () => {
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    start();
    for (let beat = 0; beat < 11; beat += 1) frame(1000 + beat * 375, kick());
    expect(on(ring)).toHaveLength(11);

    resetBeatBus();
    animations = [];
    const fast = target('ring');
    stops.push(registerBeatTarget(fast, 'ring'));
    start();
    // 187.5 BPM: the three-a-second cap alone would allow six of these eleven
    for (let beat = 0; beat < 11; beat += 1) frame(20000 + beat * 320, kick());
    expect(on(fast)).toHaveLength(5);
    // and each pulse is held under one beat
    for (const animation of on(fast).slice(1)) expect(Number(animation.options.duration)).toBeLessThan(320);
  });

  it('never starts a second animation on an element while one is running', () => {
    lasting = true;
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    start();
    frame(1000, kick());
    frame(1500, kick());
    frame(2000, kick());
    expect(on(ring)).toHaveLength(1);
    on(ring)[0].playState = 'finished';
    frame(2500, kick());
    expect(on(ring)).toHaveLength(2);
  });
});

describe('FL-0477-04 what a pulse may touch', () => {
  const ALLOWED = new Set(['transform', 'translate', 'scale', 'opacity']);
  const META = new Set(['offset', 'easing', 'composite']);

  it('every kind animates only transform, translate, scale or opacity', () => {
    for (const [kind, motion] of Object.entries(MUSIC_MOTIONS)) {
      for (const property of motion.properties) expect(ALLOWED.has(property), `${kind} ${property}`).toBe(true);
      for (const level of [0, 0.5, 1, 2]) {
        for (const keyframe of motion.keyframes(level, kind === 'bars' ? BAR_REST : 0.4)) {
          for (const key of Object.keys(keyframe)) {
            if (META.has(key)) continue;
            expect(ALLOWED.has(key), `${kind} ${key}`).toBe(true);
            expect(motion.properties as readonly string[]).toContain(key);
          }
        }
      }
    }
  });

  it('the animations actually played keep to those properties, bars one per band', () => {
    const kinds: BeatKind[] = ['ring', 'edge', 'glow', 'bars'];
    for (const kind of kinds) stops.push(registerBeatTarget(target(kind, kind === 'bars'), kind));
    start();
    frame(1000, kick());
    // three bars and three single elements
    expect(animations).toHaveLength(6);
    for (const animation of animations) {
      for (const keyframe of animation.keyframes) {
        for (const key of Object.keys(keyframe)) if (!META.has(key)) expect(ALLOWED.has(key)).toBe(true);
      }
    }
    expect(animations.filter((animation) => animation.element.tagName === 'I')).toHaveLength(3);
  });

  it('never writes a style property on the page root during frames', () => {
    const rootStyle = vi.spyOn(document.documentElement.style, 'setProperty');
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    start();
    for (let at = 1000; at < 4000; at += 34) frame(at, kick());
    expect(rootStyle).not.toHaveBeenCalled();
    // the loudness envelope goes on the registered element only
    expect(ring.style.getPropertyValue('--energy')).toBe('0.5');
  });

  it('Subtle keeps only the player kinds', () => {
    setPrefs({ motion: 'subtle' });
    const ring = target('ring');
    const row = target('row');
    stops.push(registerBeatTarget(ring, 'ring'), registerBeatTarget(row, 'row'));
    start();
    frame(1000, kick());
    expect(on(ring)).toHaveLength(1);
    expect(on(row)).toHaveLength(0);
  });
});

describe('FL-0477-04 registered targets', () => {
  it('a replaced target returns when the newer one lets go', () => {
    const mini = target('ring');
    const listen = target('ring');
    stops.push(registerBeatTarget(mini, 'ring'));
    const letGo = registerBeatTarget(listen, 'ring');
    start();
    frame(1000, kick());
    expect(on(listen)).toHaveLength(1);
    expect(on(mini)).toHaveLength(0);
    letGo();
    frame(2000, kick());
    expect(on(mini)).toHaveLength(1);
    expect(on(listen)).toHaveLength(1);
  });

  it('a replaced target that left the page does not come back', () => {
    const gone = target('ring');
    stops.push(registerBeatTarget(gone, 'ring'));
    const letGo = registerBeatTarget(target('ring'), 'ring');
    gone.remove();
    letGo();
    start();
    frame(1000, kick());
    expect(animations).toHaveLength(0);
  });

  it('holds four targets at most, letting the oldest go', () => {
    const elements = (['ring', 'edge', 'glow', 'row', 'bars'] as BeatKind[]).map((kind) => {
      const element = target(kind, kind === 'bars');
      stops.push(registerBeatTarget(element, kind));
      return element;
    });
    start();
    frame(1000, kick());
    expect(on(elements[0])).toHaveLength(0);
    for (const element of elements.slice(1, 4)) expect(on(element)).toHaveLength(1);
  });

  it('a target the cap pushed out returns when a slot frees', () => {
    const shell = (['ring', 'edge', 'bars', 'row'] as BeatKind[]).map((kind) => {
      const element = target(kind, kind === 'bars');
      stops.push(registerBeatTarget(element, kind));
      return element;
    });
    // Listen's glow is the fifth kind and pushes the mini player's ring out
    const glow = target('glow');
    const closeListen = registerBeatTarget(glow, 'glow');
    start();
    frame(1000, kick());
    expect(on(shell[0])).toHaveLength(0);
    expect(on(glow)).toHaveLength(1);
    closeListen();
    frame(2000, kick());
    expect(on(shell[0])).toHaveLength(1);
  });

  it('T-20261125-6dc8: delays each pulse by the speakers’ reported lag, and not at all when unreported', () => {
    lasting = true;
    const ring = target('ring');
    stops.push(registerBeatTarget(ring, 'ring'));
    start();
    frame(1000, kick());
    expect(on(ring)[0].options.delay).toBeUndefined();
    on(ring)[0].playState = 'finished';
    readOutputDelay({ getVisualTaps: () => ({ left: { context: { outputLatency: 0.2 } } }) });
    frame(1500, kick());
    expect(on(ring)[1].options.delay).toBe(200);
    // still waiting out its delay, it does not hold back the next beat's pulse once that one would
    // start after it has finished
    frame(1500 + Number(on(ring)[1].options.duration) + 40, kick());
    expect(on(ring)).toHaveLength(3);
    resetOutputDelay();
  });

  it('a pushed-out target that let go or left the page stays gone', () => {
    const ring = target('ring');
    const letRingGo = registerBeatTarget(ring, 'ring');
    for (const kind of ['edge', 'row', 'bars'] as BeatKind[]) stops.push(registerBeatTarget(target(kind, kind === 'bars'), kind));
    const closeListen = registerBeatTarget(target('glow'), 'glow');
    letRingGo();
    closeListen();
    start();
    frame(1000, kick());
    expect(on(ring)).toHaveLength(0);
  });
});
