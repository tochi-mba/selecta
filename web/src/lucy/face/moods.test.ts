import { describe, expect, it, vi } from 'vitest';
import { AvatarDriver, HOLD_MS, type AvatarElement } from './driver';
import { moodFor, moodFromView, OUTCOME_MS, trickAt } from './moods';
import { EMPTY_VIEW } from '../reducer';

describe('Lucy face moods', () => {
  it('stays asleep when disabled or not awake', () => {
    expect(
      moodFor({
        enabled: false, awake: true, stream: 'live', running: true, working: true,
        speaking: false, sent: false, needsYou: false, blocked: false, composing: false,
        outcome: null, now: 1000,
      }),
    ).toBe('asleep');
    expect(
      moodFor({
        enabled: true, awake: false, stream: 'live', running: false, working: false,
        speaking: false, sent: false, needsYou: false, blocked: false, composing: false,
        outcome: null, now: 1000,
      }),
    ).toBe('asleep');
  });

  it('prioritizes disconnected, needs_you, speaking, working, thinking, outcome, attentive', () => {
    const base = {
      enabled: true, awake: true, stream: 'live' as const, running: false, working: false,
      speaking: false, sent: false, needsYou: false, blocked: false, composing: false,
      outcome: null, now: 10_000,
    };
    expect(moodFor({ ...base, stream: 'reconnecting', needsYou: true })).toBe('disconnected');
    expect(moodFor({ ...base, needsYou: true, speaking: true })).toBe('needs_you');
    expect(moodFor({ ...base, running: true, speaking: true, working: true })).toBe('speaking');
    expect(moodFor({ ...base, running: true, working: true })).toBe('working');
    expect(moodFor({ ...base, running: true })).toBe('thinking');
    expect(moodFor({ ...base, outcome: { kind: 'done', at: 10_000 - OUTCOME_MS + 100 } })).toBe('done');
    expect(moodFor({ ...base, outcome: { kind: 'done', at: 10_000 - OUTCOME_MS - 10 }, composing: true })).toBe('attentive');
  });

  it('derives working and needs_you directly from LucyView', () => {
    const workingView = {
      ...EMPTY_VIEW,
      run: { id: 'r1', turn: 't1', state: 'running_tools' as const, cycles: 1, steps: 1, limits: {}, usage: {}, error: null },
    };
    expect(moodFromView(workingView)).toBe('working');
    expect(trickAt(0)).toBe('surprise');
    expect(trickAt(5)).toBe('surprise');
  });
});

describe('AvatarDriver', () => {
  it('holds short outcome moods briefly and applies only the latest queued mood', () => {
    const calls: string[] = [];
    const face = {
      play: (a: string) => calls.push(`play:${a}`),
      reset: () => calls.push('reset'),
      sleep: () => calls.push('sleep'),
      wake: () => calls.push('wake'),
      input: (active?: boolean) => calls.push(`input:${Boolean(active)}`),
      startWaiting: (opts?: { variant?: 'default' | 'wrap' }) => calls.push(`wait:${opts?.variant ?? 'default'}`),
      stopWaiting: () => calls.push('stopWaiting'),
    } as unknown as AvatarElement;

    let scheduled: (() => void) | undefined;
    const timers = {
      set: vi.fn((cb: () => void, ms: number) => {
        expect(ms).toBe(HOLD_MS);
        scheduled = cb;
        return 1;
      }),
      clear: vi.fn(),
    };

    const driver = new AvatarDriver(face, timers);
    driver.set('sent');
    driver.set('thinking');
    driver.set('working');
    expect(calls).toEqual(['play:send']);
    scheduled?.();
    expect(calls).toEqual(['play:send', 'wait:wrap']);
    driver.destroy();
  });
});
