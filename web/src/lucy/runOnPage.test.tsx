import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useLucyMoves } from '../cloud/lucyMoves';
import { askWords, type AskPhase, type AskState } from '../devices/playOn';
import type { PlayerLike } from '../playerContract';
import { runOnPage, songIndexOf } from './runOnPage';

const DEVICES = [
  { device_id: 'dev_kitchen', name: 'Kitchen speaker', online: true },
  { device_id: 'dev_phone', name: 'Phone', online: false },
];

describe('the page’s own part of an accepted action', () => {
  it('counts a position from 1 and an index from 0', () => {
    expect(songIndexOf({ position: 3 })).toBe(2);
    expect(songIndexOf({ song_index: 3 })).toBe(3);
    expect(songIndexOf({ index: 0 })).toBe(0);
    expect(songIndexOf({ position: 0 })).toBeNull();
    expect(songIndexOf({})).toBeNull();
  });

  it('skips with the app’s player and says where it went', async () => {
    const player = { playFrom: vi.fn(async () => {}) } as unknown as PlayerLike;
    expect(await runOnPage({ kind: 'mix.skipTo', args: { position: 9 } }, player)).toEqual({ outcome: 'applied', message: 'Skipped to song 9.' });
    expect(player.playFrom).toHaveBeenCalledWith(8);
  });

  it('says it could not skip when the player refused, or had nowhere to go', async () => {
    const player = { playFrom: vi.fn(async () => { throw new Error('Nothing to play.'); }) } as unknown as PlayerLike;
    expect(await runOnPage({ kind: 'mix.skipTo', args: { position: 2 } }, player)).toEqual({ outcome: 'failed', message: 'Nothing to play.' });
    expect((await runOnPage({ kind: 'mix.skipTo', args: {} }, player)).outcome).toBe('failed');
    expect((await runOnPage({ kind: 'mix.skipTo', args: { position: 2 } }, null)).outcome).toBe('failed');
  });

  /** The shell's Move with the speaker picker's ask: each ask says "asking", then the device's
   * answer comes as the picker's state (`usePlayOn().state`). */
  function shell(answer: AskPhase | null, enabled = true) {
    let phase: AskState = null;
    let rerender: (props: { state: AskState }) => void = () => {};
    const ask = vi.fn(async (device: { device_id: string; name: string }) => {
      phase = { phase: 'asking', device: device.name, deviceId: device.device_id };
      act(() => rerender({ state: phase }));
      phase = answer === null ? null : { phase: answer, device: device.name, deviceId: device.device_id };
      // the device answers a moment later, as the event stream delivers it
      setTimeout(() => act(() => rerender({ state: phase })), 0);
    });
    const hook = renderHook(({ state }: { state: AskState }) => useLucyMoves({ enabled, devices: () => DEVICES, ask, state }), { initialProps: { state: null as AskState } });
    rerender = hook.rerender;
    return { ask, unmount: hook.unmount };
  }

  it('moves the music by the shell’s own Move, and says what the device answered', async () => {
    const started = shell('starting');
    const answer = await runOnPage({ kind: 'playback.moveTo', args: { device_id: 'dev_kitchen', device: 'Kitchen speaker' } }, null);
    expect(started.ask).toHaveBeenCalledWith({ device_id: 'dev_kitchen', name: 'Kitchen speaker' }, null, true);
    expect(answer).toEqual({ outcome: 'applied', message: 'Kitchen speaker is taking the music over from here.' });
    // by name alone, too
    await runOnPage({ kind: 'playback.moveTo', args: { device: 'kitchen speaker' } }, null);
    expect(started.ask).toHaveBeenCalledTimes(2);
    started.unmount();
    // the ask settled and forgotten: the device is the speaker now
    const taken = shell(null);
    expect(await runOnPage({ kind: 'playback.moveTo', args: { device_id: 'dev_kitchen' } }, null)).toEqual({ outcome: 'applied', message: 'The music is on Kitchen speaker now.' });
    taken.unmount();
  });

  it('reports a device that declined, needs a tap or did not answer in the speaker picker’s words', async () => {
    for (const phase of ['declined', 'needs_gesture', 'no_answer', 'needs_music'] as const) {
      const one = shell(phase);
      expect(await runOnPage({ kind: 'playback.moveTo', args: { device_id: 'dev_kitchen' } }, null)).toEqual({ outcome: 'failed', message: askWords(phase, 'Kitchen speaker') });
      one.unmount();
    }
  });

  it('says so when the device is not open, or when nothing on the page can move the music', async () => {
    const open = shell('starting');
    expect(await runOnPage({ kind: 'playback.moveTo', args: { device_id: 'dev_phone' } }, null)).toEqual({ outcome: 'failed', message: 'Phone isn’t open right now. Open SelectaDJ on it, then ask Lucy again.' });
    expect(open.ask).not.toHaveBeenCalled();
    open.unmount();
    // the flag off: nobody answers the ask
    const off = shell('starting', false);
    expect((await runOnPage({ kind: 'playback.moveTo', args: { device_id: 'dev_kitchen' } }, null)).outcome).toBe('failed');
    expect(off.ask).not.toHaveBeenCalled();
    off.unmount();
  });

  it('refuses a kind this page cannot do, in words', async () => {
    expect((await runOnPage({ kind: 'room.open', args: {} }, null)).outcome).toBe('failed');
  });
});
