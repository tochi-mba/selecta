import { act, render } from '@testing-library/react';
import { StrictMode, createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resetPrefs, setPrefs } from '../state/prefs';
import { DotMatrix } from './DotMatrix';
import type { DotMatrixDriver } from './dotMatrixEngine';

/** The component's own guards, with the browser's observers stood in for: it asks for no animation
 * frame off screen, in a hidden tab, under Still or under the computer's reduced-motion setting,
 * and it does when it is on screen and asked to move, so the guard tests are not vacuous. */

let seen: ((entries: Partial<IntersectionObserverEntry>[]) => void) | null = null;
let frames = 0;
let queued: ((time: number) => void)[] = [];
let reduced = false;
let draws = 0;

class Seen {
  constructor(callback: (entries: Partial<IntersectionObserverEntry>[]) => void) { seen = callback; }
  observe() {}
  disconnect() {}
}
class Sized {
  constructor(private callback: (entries: { contentRect: { width: number; height: number } }[]) => void) {}
  observe() { this.callback([{ contentRect: { width: 320, height: 120 } }]); }
  disconnect() {}
}

function visible(on: boolean) {
  act(() => seen?.([{ isIntersecting: on }]));
}

/** Run the frames asked for so far, as the browser would on its next paint. */
function flush() {
  const runs = queued;
  queued = [];
  act(() => { for (const run of runs) run(performance.now()); });
}

function hidden(on: boolean) {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (on ? 'hidden' : 'visible') });
  act(() => { document.dispatchEvent(new Event('visibilitychange')); });
}

beforeEach(() => {
  seen = null;
  frames = 0;
  draws = 0;
  reduced = false;
  vi.stubGlobal('IntersectionObserver', Seen);
  vi.stubGlobal('ResizeObserver', Sized);
  queued = [];
  vi.stubGlobal('requestAnimationFrame', vi.fn((run: (time: number) => void) => { frames += 1; queued.push(run); return frames; }));
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
    matches: query.includes('reduced-motion') ? reduced : false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })));
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => ({
    clearRect: () => undefined,
    beginPath: () => undefined,
    moveTo: () => undefined,
    arc: () => undefined,
    fill: () => { draws += 1; },
    globalAlpha: 1,
    fillStyle: '',
  }) as unknown as CanvasRenderingContext2D);
});

afterEach(() => {
  hidden(false);
  resetPrefs();
});

function mount() {
  const driver = createRef<DotMatrixDriver>();
  const view = render(<div><DotMatrix driver={driver} /></div>);
  return { driver, view };
}

describe('the dot matrix component', () => {
  it('is decoration: hidden from screen readers, and lets presses through', () => {
    const { view } = mount();
    const host = view.container.querySelector('.dot-matrix')!;
    expect(host).toHaveAttribute('aria-hidden', 'true');
    expect(host.querySelector('canvas')).not.toBeNull();
  });

  it('asks for frames when on screen and asked to move (the guards below are not vacuous)', () => {
    const { driver } = mount();
    visible(true);
    expect(frames).toBe(1);
    flush();
    // the arrival frame was drawn and nothing else was asked for: it does not move on its own
    expect(queued).toHaveLength(0);
    act(() => driver.current!.pulse());
    expect(frames).toBe(2);
  });

  it('asks for no frame while off screen', () => {
    const { driver } = mount();
    visible(false);
    act(() => {
      driver.current!.pulse();
      driver.current!.follow(() => 0.5);
      driver.current!.crossfade(1);
    });
    expect(frames).toBe(0);
  });

  it('asks for no frame while the tab is hidden', () => {
    const { driver } = mount();
    visible(true);
    hidden(true);
    const before = frames;
    act(() => {
      driver.current!.pulse();
      driver.current!.follow(() => 0.5);
    });
    expect(frames).toBe(before);
  });

  it('under Still draws one still frame and asks for no animation frame', () => {
    setPrefs({ motion: 'still' });
    const { driver } = mount();
    visible(true);
    act(() => {
      driver.current!.pulse();
      driver.current!.follow(() => 0.5);
    });
    expect(frames).toBe(0);
    expect(draws).toBeGreaterThan(0);
  });

  it('under the computer’s reduced-motion setting draws one still frame and asks for no animation frame', () => {
    reduced = true;
    const { driver } = mount();
    visible(true);
    act(() => {
      driver.current!.pulse();
      driver.current!.crossfade(0.9);
    });
    expect(frames).toBe(0);
    expect(draws).toBeGreaterThan(0);
  });

  it('never makes or touches a sound', () => {
    const { view } = mount();
    expect(view.container.querySelector('audio, video')).toBeNull();
  });

  it('keeps painting after React StrictMode mount -> cleanup -> remount', () => {
    const driver = createRef<DotMatrixDriver>();
    render(<StrictMode><div><DotMatrix driver={driver} /></div></StrictMode>);
    visible(true);
    expect(frames).toBeGreaterThan(0);
    flush();
    expect(draws).toBeGreaterThan(0);
    const before = frames;
    act(() => driver.current!.pulse());
    expect(frames).toBeGreaterThan(before);
  });
});
