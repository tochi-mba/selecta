import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { MixItem } from '../api';
import { feelOn } from '../feel/root';
import { setFlags } from '../flags';
import { setPrefs } from '../state/prefs';
import { seam, songs } from '../test/backend';
import { announceBuilt, BuildMoment, classifyArcMove } from './BuildMoment';

afterEach(() => {
  setFlags(null);
  setPrefs({ motion: 'subtle' });
});

describe('BuildMoment song-arc visualizer', () => {
  it('classifies stem, wordplay, cut, harmonic blend, and planning moves accurately', () => {
    const [a, b, c, d] = songs(
      seam('ready', 's1', { label: 'Intertwined stems', style: 'stem_intertwine' }),
      seam('ready', 's2', { label: 'Word hand-off', style: 'wordplay_bridge' }),
      seam('ready', 's3', { label: 'Cut on one', style: 'cut_on_one' }),
    );
    expect(classifyArcMove(a).kind).toBe('planning');
    expect(classifyArcMove(b).kind).toBe('stem');
    expect(classifyArcMove({ ...c, seam: { ...c.seam!, settings: { phrase: 'midnight' } } })).toMatchObject({ kind: 'wordplay', phrase: 'midnight' });
    expect(classifyArcMove(d).kind).toBe('cut');
  });

  it('replays when a mix is rebuilt while mounted and lets listeners inspect & jump in interactive mode', () => {
    const mix: MixItem[] = songs(
      seam('ready', 's1', { label: 'Intertwined stems', style: 'stem_intertwine' }),
      seam('ready', 's2', { label: 'Word hand-off', style: 'wordplay_bridge' }),
    ).map((item, idx) => ({ ...item, energy: 0.3 + idx * 0.25 }));
    const onJump = vi.fn();
    const onClose = vi.fn();

    render(<BuildMoment mix={mix} currentIndex={0} open onClose={onClose} onJumpToSong={onJump} />);
    expect(screen.getByRole('region', { name: /Mix arc/i })).toBeInTheDocument();
    expect(document.querySelectorAll('.bm-arc')).toHaveLength(2);
    expect(document.querySelector('.bm-arc-stem .bm-arc-braid')).not.toBeNull();
    expect(document.querySelector('.bm-arc-wordplay')).not.toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /Jump to song 2/i }));
    expect(onJump).toHaveBeenCalledWith(1);
    expect(onClose).toHaveBeenCalled();
  });

  it('subscribes to announceBuilt while already mounted under expressive moments', () => {
    setFlags({ 'app.feel': true, 'app.motion_choice': true });
    setPrefs({ motion: 'expressive' });
    document.documentElement.dataset.feel = 'depth motion moments music ambient';
    expect(feelOn('moments')).toBe(true);
    const mix = songs(seam('ready', 's1', { label: 'Smooth blend', style: 'harmonic_blend' }));
    render(<BuildMoment />);
    expect(document.querySelector('.build-moment')).toBeNull();
    act(() => { announceBuilt(mix); });
    expect(document.querySelector('.build-moment')).not.toBeNull();
    expect(document.querySelectorAll('.build-moment-node')).toHaveLength(2);
  });
});
