import { renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { releaseAudio, takeAudio } from '../audio/focus';
import { useShellPreviews } from './useShellPreviews';

// ADR-0475 F44 (T-20261124-2629): previews and the Cloud shell's mix share one sound per device.

const toasts = vi.hoisted(() => ({ show: vi.fn() }));
vi.mock('../ui/toasts', () => ({ showToast: toasts.show }));

const player = (phase: string) => {
  const one = { state: { phase }, togglePause: vi.fn(async () => { one.state.phase = one.state.phase === 'playing' ? 'paused' : 'playing'; }) };
  return one;
};
const other = () => new BroadcastChannel('selecta-audio');

afterEach(() => { toasts.show.mockReset(); });

describe('one sound per device, previews included', () => {
  it('a preview in this tab pauses the mix and brings it back when it ends', async () => {
    const mix = player('playing');
    const hook = renderHook(() => useShellPreviews({ player: mix, speaking: () => true, playing: true }));
    takeAudio({ id: 'match', label: 'A harmonic match preview', stop: () => undefined });
    expect(mix.togglePause).toHaveBeenCalledTimes(1);
    releaseAudio('match');
    await waitFor(() => expect(mix.togglePause).toHaveBeenCalledTimes(2));
    expect(mix.state.phase).toBe('playing');
    hook.unmount();
  });

  it('a preview in another tab pauses the mix here and says why; a mix start there does not', async () => {
    const mix = player('playing');
    const hook = renderHook(() => useShellPreviews({ player: mix, speaking: () => true, playing: true }));
    const there = other();
    there.postMessage({ playing: 'tab-b', kind: 'mix' });
    await new Promise((done) => setTimeout(done, 30));
    expect(mix.togglePause).not.toHaveBeenCalled();
    there.postMessage({ playing: 'tab-b', kind: 'preview' });
    await waitFor(() => expect(mix.togglePause).toHaveBeenCalledTimes(1));
    expect(toasts.show).toHaveBeenCalledWith(expect.stringContaining('another tab'));
    there.close();
    hook.unmount();
  });

  it('the mix starting here stops a preview in another tab', async () => {
    const there = other();
    const heard = vi.fn();
    there.onmessage = (event) => heard(event.data);
    const hook = renderHook(() => useShellPreviews({ player: player('playing'), speaking: () => true, playing: true }));
    await waitFor(() => expect(heard).toHaveBeenCalledWith(expect.objectContaining({ kind: 'mix' })));
    there.close();
    hook.unmount();
  });
});
