/**
 * Turning a Mood into imperative calls on `<agent-robot-avatar>` (CX ArtLab, MIT).
 *
 * Short moods (sent, done, failed, blocked) hold briefly so the animation is readable;
 * if newer moods arrive during a hold, only the latest waiting mood is kept.
 */
import type { Mood } from './moods';

export interface AvatarElement extends HTMLElement {
  play(action: string): unknown;
  reset(): unknown;
  sleep(): unknown;
  wake(): unknown;
  input(active?: boolean): unknown;
  startWaiting(options?: { variant?: 'default' | 'wrap' }): unknown;
  stopWaiting(): unknown;
}

export interface FaceDriver {
  set(mood: Mood): void;
  trick(action: string): void;
  destroy(): void;
}

export interface Timers {
  set(callback: () => void, ms: number): unknown;
  clear(handle: unknown): void;
}

export const HOLD_MS = 900;

const SHORT: ReadonlySet<Mood> = new Set(['sent', 'done', 'failed', 'blocked']);

const defaultTimers: Timers = {
  set: (callback, ms) => window.setTimeout(callback, ms),
  clear: (handle) => window.clearTimeout(handle as number),
};

function settle(result: unknown): void {
  if (result instanceof Promise) result.catch(() => { /* a face animation that fails changes nothing the page relies on */ });
}

export function isAvatarUpgraded(element: HTMLElement | null): element is AvatarElement {
  return element !== null && typeof (element as Partial<AvatarElement>).startWaiting === 'function';
}

export class AvatarDriver implements FaceDriver {
  readonly #face: AvatarElement;
  readonly #timers: Timers;
  #current: Mood | null = null;
  #waiting: Mood | null = null;
  #hold: unknown = null;

  constructor(face: AvatarElement, timers: Timers = defaultTimers) {
    this.#face = face;
    this.#timers = timers;
  }

  set(mood: Mood): void {
    if (this.#hold !== null) {
      this.#waiting = mood;
      return;
    }
    this.#apply(mood);
  }

  trick(action: string): void {
    if (this.#hold !== null) {
      this.#timers.clear(this.#hold);
      this.#hold = null;
    }
    this.#waiting = null;
    settle(this.#face.stopWaiting());
    settle(this.#face.input(false));
    settle(this.#face.play(action));
  }

  destroy(): void {
    if (this.#hold !== null) this.#timers.clear(this.#hold);
    this.#hold = null;
    this.#waiting = null;
  }

  #apply(mood: Mood): void {
    if (mood === this.#current) return;
    this.#leave(this.#current);
    this.#current = mood;
    this.#enter(mood);
    if (SHORT.has(mood)) {
      this.#hold = this.#timers.set(() => {
        this.#hold = null;
        const next = this.#waiting;
        this.#waiting = null;
        if (next !== null) this.#apply(next);
      }, HOLD_MS);
    }
  }

  #leave(mood: Mood | null): void {
    if (mood === 'thinking' || mood === 'working') settle(this.#face.stopWaiting());
    else if (mood === 'attentive' || mood === 'speaking') settle(this.#face.input(false));
    else if (mood === 'asleep') settle(this.#face.wake());
  }

  #enter(mood: Mood): void {
    const face = this.#face;
    switch (mood) {
      case 'asleep':
        settle(face.sleep());
        return;
      case 'idle':
        settle(face.reset());
        return;
      case 'attentive':
      case 'speaking':
        settle(face.input(true));
        return;
      case 'sent':
        settle(face.play('send'));
        return;
      case 'thinking':
        settle(face.startWaiting());
        return;
      case 'working':
        settle(face.startWaiting({ variant: 'wrap' }));
        return;
      case 'needs_you':
        settle(face.play('warning'));
        return;
      case 'blocked':
        settle(face.play('blocked'));
        return;
      case 'done':
        settle(face.play('success'));
        return;
      case 'failed':
        settle(face.play('failure'));
        return;
      case 'disconnected':
        settle(face.play('connection-error'));
        return;
    }
  }
}
