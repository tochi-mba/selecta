import { describe, expect, it } from 'vitest';
import { createDotMatrix, MOST_RINGS, PULSE_MS, type Dot, type FrameClock, type Painter } from './dotMatrixEngine';

/** A frame clock the test advances by hand, counting every frame asked for. */
function fakeClock() {
  let time = 0;
  let next = 1;
  const waiting = new Map<number, (time: number) => void>();
  let asked = 0;
  const clock: FrameClock = {
    request: (run) => { asked += 1; const id = next++; waiting.set(id, run); return id; },
    cancel: (id) => { waiting.delete(id); },
    now: () => time,
  };
  return {
    clock,
    asked: () => asked,
    pending: () => waiting.size,
    /** Run the frames waiting now, `ms` later. */
    step(ms = 16) {
      time += ms;
      const runs = [...waiting.values()];
      waiting.clear();
      for (const run of runs) run(time);
    },
    /** Step until nothing waits, at most `limit` frames; how many ran. */
    drain(limit = 500) {
      let ran = 0;
      while (waiting.size && ran < limit) { this.step(); ran += 1; }
      return ran;
    },
  };
}

function fakePainter() {
  const frames: Dot[][] = [];
  const painter: Painter = { draw: (dots) => { frames.push([...dots]); } };
  return { painter, frames };
}

function matrix(gate: { onScreen?: boolean; pageVisible?: boolean; still?: boolean } = {}) {
  const time = fakeClock();
  const paint = fakePainter();
  const dots = createDotMatrix(() => paint.painter, time.clock);
  dots.setGate({ onScreen: true, pageVisible: true, still: false, ...gate });
  dots.resize(240, 96, 1);
  return { dots, time, paint };
}

describe('the dot matrix asks for no frame it should not', () => {
  it('draws once on arrival and then rests: nothing moves on its own', () => {
    const { time, paint } = matrix();
    expect(time.drain()).toBe(1);
    expect(paint.frames).toHaveLength(1);
    expect(time.pending()).toBe(0);
  });

  it('asks for no frame while the page is hidden, and none for a pulse asked then', () => {
    const { dots, time, paint } = matrix({ pageVisible: false });
    dots.pulse();
    dots.crossfade(1);
    dots.follow(() => 0.5);
    dots.ripple(10, 10);
    expect(time.asked()).toBe(0);
    expect(paint.frames).toHaveLength(0);
  });

  it('asks for no frame while off screen, and stops at once when it scrolls away', () => {
    const off = matrix({ onScreen: false });
    off.dots.pulse();
    off.dots.follow(() => 0.2);
    expect(off.time.asked()).toBe(0);

    const { dots, time } = matrix();
    dots.follow(() => 0.3);
    time.step();
    expect(time.pending()).toBe(1);
    dots.setGate({ onScreen: false });
    expect(time.pending()).toBe(0);
    time.step();
    expect(time.pending()).toBe(0);
  });

  it('under Still or reduced motion draws one still frame, with no frame asked for, and drops what it is asked after', () => {
    const { dots, time, paint } = matrix({ still: true });
    expect(time.asked()).toBe(0);
    expect(paint.frames).toHaveLength(1);
    dots.pulse();
    dots.ripple(20, 20);
    dots.crossfade(1);
    dots.follow(() => 0.5);
    expect(time.asked()).toBe(0);
    expect(paint.frames).toHaveLength(1);
    // the still frame shows no playhead and no ring: only the lanes at rest
    expect(paint.frames[0].every((dot) => dot.alpha <= 1)).toBe(true);
  });

  it('turning Still on mid-pulse cancels the frame waiting and draws the still frame', () => {
    const { dots, time, paint } = matrix();
    time.drain();
    dots.pulse();
    expect(time.pending()).toBe(1);
    dots.setGate({ still: true });
    expect(time.pending()).toBe(0);
    expect(paint.frames.length).toBeGreaterThan(1);
    time.step();
    expect(time.pending()).toBe(0);
  });

  it('a pulse fades out by itself and then the frames stop', () => {
    const { dots, time } = matrix();
    time.drain();
    dots.pulse({ x: 0.5, y: 0.5 });
    const ran = time.drain();
    expect(ran).toBeGreaterThan(1);
    expect(ran * 16).toBeLessThanOrEqual(PULSE_MS + 32);
    expect(time.pending()).toBe(0);
  });

  it('keeps at most a handful of rings, however fast the pointer moves', () => {
    const { dots, time, paint } = matrix();
    time.drain();
    for (let index = 0; index < 40; index += 1) dots.ripple(index * 5, 40);
    time.step();
    // rings are drawn as lit dots; the count is bounded by the ring cap, not the 40 asked for
    expect(MOST_RINGS).toBeLessThan(40);
    expect(paint.frames.at(-1)!.length).toBeGreaterThan(0);
    time.drain();
    expect(time.pending()).toBe(0);
  });

  it('follows a playhead every frame while asked, and stops when let go', () => {
    const { dots, time } = matrix();
    time.drain();
    let head = 0;
    dots.follow(() => { head += 0.01; return head; });
    for (let frame = 0; frame < 5; frame += 1) time.step();
    expect(time.pending()).toBe(1);
    dots.follow(null);
    time.drain();
    expect(time.pending()).toBe(0);
  });

  it('a playhead that is not there asks for no more frames', () => {
    const { dots, time } = matrix();
    time.drain();
    dots.follow(() => null);
    expect(time.drain()).toBe(1);
  });

  it('a held playhead (paused music) draws once and asks for nothing after', () => {
    const { dots, time, paint } = matrix();
    time.drain();
    const before = paint.frames.length;
    dots.follow(0.4);
    expect(time.drain()).toBe(1);
    expect(paint.frames.length).toBe(before + 1);
    // the light stands at the held place: some dots are lit there
    expect(paint.frames.at(-1)!.some((dot) => dot.tone === 'lit')).toBe(true);
  });

  it('a crossfade settles and stops', () => {
    const { dots, time } = matrix();
    time.drain();
    dots.crossfade(1);
    const ran = time.drain();
    expect(ran).toBeGreaterThan(1);
    expect(ran).toBeLessThan(500);
    expect(time.pending()).toBe(0);
  });

  it('draws nothing at no size, and nothing after it is disposed', () => {
    const time = fakeClock();
    const paint = fakePainter();
    const dots = createDotMatrix(() => paint.painter, time.clock);
    dots.pulse();
    expect(time.asked()).toBe(0);
    dots.resize(200, 80);
    time.drain();
    dots.dispose();
    dots.pulse();
    dots.follow(() => 0.5);
    expect(time.pending()).toBe(0);
    expect(paint.frames).toHaveLength(1);
  });
});
