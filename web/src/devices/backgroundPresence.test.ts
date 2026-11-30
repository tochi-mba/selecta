import { describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { beatOnEngineChange, watchPresence } from './backgroundPresence';
import type { Speaker } from './playbackWire';

// devices.background_play: the speaker tells the session where it stands the moment its page
// hides, shows, freezes or unloads, and whenever its engine changes, rather than at a timer a
// hidden page may not run.

class FakeTarget {
  visibilityState: DocumentVisibilityState = 'visible';
  private listeners = new Map<string, Set<(event: Event) => void>>();
  addEventListener(type: string, listen: (event: Event) => void) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(listen);
  }
  removeEventListener(type: string, listen: (event: Event) => void) { this.listeners.get(type)?.delete(listen); }
  fire(type: string, event: Partial<PageTransitionEvent> = {}) {
    for (const listen of [...(this.listeners.get(type) ?? [])]) listen({ type, ...event } as Event);
  }
}

const watched = (speaking = true) => {
  const doc = new FakeTarget();
  const win = new FakeTarget();
  const beat = vi.fn();
  const look = vi.fn();
  const stop = watchPresence({ speaking: () => speaking, beat, look, doc, win });
  return { doc, win, beat, look, stop };
};

describe('the page changing', () => {
  it('beats at once when the page hides, and beats and looks again when it shows', () => {
    const { doc, beat, look } = watched();
    doc.visibilityState = 'hidden';
    doc.fire('visibilitychange');
    expect(beat).toHaveBeenCalledTimes(1);
    expect(look).not.toHaveBeenCalled();
    doc.visibilityState = 'visible';
    doc.fire('visibilitychange');
    expect(beat).toHaveBeenCalledTimes(2);
    expect(look).toHaveBeenCalledTimes(1);
  });

  it('only looks when this device is not the speaker', () => {
    const { doc, beat, look } = watched(false);
    doc.fire('visibilitychange');
    expect(beat).not.toHaveBeenCalled();
    expect(look).toHaveBeenCalledTimes(1);
  });

  it('sends one last beat that outlives a freeze, and beats again on resume', () => {
    const { doc, beat } = watched();
    doc.visibilityState = 'hidden';
    doc.fire('freeze');
    expect(beat).toHaveBeenLastCalledWith({ keepalive: true });
    doc.visibilityState = 'visible';
    doc.fire('resume');
    expect(beat).toHaveBeenLastCalledWith();
  });

  it('says the music paused when the page unloads, and only background for the back-forward cache', () => {
    const { win, beat } = watched();
    win.fire('pagehide', { persisted: false });
    expect(beat).toHaveBeenLastCalledWith({ keepalive: true, leaving: true });
    win.fire('pagehide', { persisted: true });
    expect(beat).toHaveBeenLastCalledWith({ keepalive: true });
  });

  it('does nothing with the flag off, as before', () => {
    setFlags({ 'devices.background_play': false });
    const { doc, win, beat, look } = watched();
    doc.fire('visibilitychange');
    doc.fire('freeze');
    win.fire('pagehide', { persisted: false });
    expect(beat).not.toHaveBeenCalled();
    expect(look).not.toHaveBeenCalled();
  });

  it('stops listening when told to', () => {
    const { doc, beat, stop } = watched();
    stop();
    doc.fire('visibilitychange');
    expect(beat).not.toHaveBeenCalled();
  });
});

describe('the engine changing', () => {
  const engine = () => {
    let state = { phase: 'playing', output: { status: 'output_unverified' } };
    const watchers = new Set<(next: typeof state) => void>();
    const speaker = {
      start: vi.fn(), stop: vi.fn(), pause: vi.fn(), resume: vi.fn(), position: () => null, active: () => true,
      state: () => state,
      onState: (watch: (next: typeof state) => void) => { watchers.add(watch); return () => watchers.delete(watch); },
    } as unknown as Speaker;
    const change = (next: Partial<typeof state>) => { state = { ...state, ...next }; for (const watch of watchers) watch(state); };
    return { speaker, change };
  };

  it('beats when the phase or the output status changes, and not otherwise', () => {
    const { speaker, change } = engine();
    const beat = vi.fn();
    beatOnEngineChange(speaker, () => true, beat);
    change({});
    expect(beat).not.toHaveBeenCalled();
    change({ phase: 'paused' });
    change({ output: { status: 'interrupted' } });
    expect(beat).toHaveBeenCalledTimes(2);
  });

  it('says nothing while this device is not the speaker', () => {
    const { speaker, change } = engine();
    const beat = vi.fn();
    beatOnEngineChange(speaker, () => false, beat);
    change({ phase: 'paused' });
    expect(beat).not.toHaveBeenCalled();
  });

  it('needs an engine that says what it does', () => {
    const plain = { start: vi.fn(), stop: vi.fn(), pause: vi.fn(), resume: vi.fn(), position: () => null, active: () => false } as unknown as Speaker;
    expect(() => beatOnEngineChange(plain, () => true, vi.fn())()).not.toThrow();
    expect(() => beatOnEngineChange(null, () => true, vi.fn())()).not.toThrow();
  });
});
