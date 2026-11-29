import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixItem } from '../api';
import { noteHandoffHeard, resetHandoffHeard } from '../audio/handoffHeard';
import { setFlags } from '../flags';
import { SetPlayer, type NowState } from '../player';
import { seam, songs } from '../test/backend';
import { FirstListenRecap } from './FirstListenRecap';
import {
  BLENDS_HEARD_KEY, blendsBeforeVisit, blendsHeardHere, blendsThisVisit, FIRST_BLENDS_OPEN, FIRST_RECAP_KEY,
  noteBlendRated, noteSeamScores, recapLines, recapOf, resetFirstListenForTests, watchFirstListen,
} from './firstListen';

/** What a player says once a blend has played to its end here, on screen. */
const heard = (from: number, more: Partial<Parameters<typeof noteHandoffHeard>[0]> = {}) => act(() => {
  noteHandoffHeard({ fromIndex: from, intoIndex: from + 1, fromSongId: from + 1, intoSongId: from + 2, seamKey: `k${from + 1}`, ...more });
});

/** A fresh device, or one with `kept` in its storage, counting from now. */
function device(kept: Record<string, string> = {}) {
  window.localStorage.clear();
  for (const [key, value] of Object.entries(kept)) window.localStorage.setItem(key, value);
  resetHandoffHeard();
  resetFirstListenForTests();
  watchFirstListen();
}

const mix: MixItem[] = songs(seam('ready', 'k1'), seam('ready', 'k2'), seam('ready', 'k3'));

beforeEach(() => device());
afterEach(() => {
  setFlags(null);
  resetFirstListenForTests();
  resetHandoffHeard();
  window.localStorage.clear();
});

describe('counting the blends a device has heard (T-20261126-7a23)', () => {
  it('starts a new device at none and counts each blend heard to its end, across visits', () => {
    expect(blendsHeardHere()).toBe(0);
    expect(window.localStorage.getItem(BLENDS_HEARD_KEY)).toBe('0');
    heard(0);
    heard(1);
    expect(blendsHeardHere()).toBe(2);
    expect(blendsBeforeVisit()).toBe(0);
    expect(blendsThisVisit()).toHaveLength(2);
    // the next visit carries on from what was kept
    resetHandoffHeard();
    resetFirstListenForTests();
    watchFirstListen();
    expect(blendsHeardHere()).toBe(2);
    expect(blendsBeforeVisit()).toBe(2);
    expect(blendsThisVisit()).toHaveLength(0);
  });

  it('starts a device already in use past its first blends, so it is never told this is new', () => {
    device({ 'selecta.startedAMix': '1' });
    expect(blendsHeardHere()).toBe(FIRST_BLENDS_OPEN);
    device({ 'selecta.firstHandoffSeen': '1' });
    expect(blendsBeforeVisit()).toBe(FIRST_BLENDS_OPEN);
    // a count already kept is trusted over those signs
    device({ 'selecta.startedAMix': '1', [BLENDS_HEARD_KEY]: '1' });
    expect(blendsHeardHere()).toBe(1);
  });

  it('counts once however many times it is asked to watch', () => {
    watchFirstListen();
    watchFirstListen();
    heard(0);
    expect(blendsHeardHere()).toBe(1);
  });
});

describe('what a first listen came to (T-20261126-aa2d)', () => {
  it('counts different blends and the songs they joined, from what was heard and nothing else', () => {
    heard(0);
    heard(1);
    heard(1);
    const recap = recapOf(mix, blendsThisVisit(), new Map());
    expect(recap).toEqual({ blends: 2, songs: 3, best: null, links: [] });
    expect(recapLines(recap, true)).toEqual(['Your first listen', '3 songs flowed into each other across 2 blends.']);
    expect(recapLines({ blends: 1, songs: 2, best: null, links: [] }, false)).toEqual(['Your listen so far', '2 songs flowed together in 1 blend.']);
  });

  it('names the blend the member liked before any score, and never one they marked bad', () => {
    heard(0);
    noteBlendRated('k1', 'bad');
    heard(1);
    heard(2);
    const scores = new Map([['1>2', 0.9], ['2>3', 0.4], ['3>4', 0.7]]);
    // the highest score belongs to the blend marked bad, so the next one is the strongest
    expect(recapOf(mix, blendsThisVisit(), scores).best).toEqual({ from: 'Song 3', into: 'Song 4', by: 'planner' });
    noteBlendRated('k3', 'good');
    const recap = recapOf(mix, blendsThisVisit(), scores);
    expect(recap.best).toEqual({ from: 'Song 3', into: 'Song 4', by: 'you' });
    expect(recapLines(recap, true)).toContain('Your favourite blend: Song 3 into Song 4.');
  });

  it('calls a blend the strongest only by the planner’s own score, and only with more than one heard', () => {
    noteSeamScores([{ from: 1, to: 2, score: 0.3 }, { from: 2, to: 3, score: 0.75 }, { from: 9 }, null as never]);
    heard(0);
    expect(recapOf(mix, blendsThisVisit()).best).toBeNull();
    heard(1);
    const recap = recapOf(mix, blendsThisVisit());
    expect(recap.best).toEqual({ from: 'Song 2', into: 'Song 3', by: 'planner' });
    expect(recapLines(recap, true)).toContain('The strongest blend, by SelectaDJ’s own score: Song 2 into Song 3.');
    // with no score known for what was heard, nothing is called the best
    expect(recapOf(mix, blendsThisVisit(), new Map()).best).toBeNull();
  });

  it('names a lyric link only for a finished word hand-off that was really heard', () => {
    const worded: MixItem[] = songs(
      { settings: { move: 'word_blend', phrase: 'midnight' }, state: { status: 'ready', key: 'k1', passed: true, style: 'word_blend' } },
      { settings: { move: 'word_blend', phrase: 'fire' }, state: { status: 'ready', key: 'k2', passed: true, style: 'bass_swap_blend', fell_back: true } },
      { settings: { move: 'word_blend', phrase: 'rain' }, state: { status: 'ready', key: 'k3', passed: true, style: 'word_blend' } },
    );
    heard(0);
    heard(1);
    const recap = recapOf(worded, blendsThisVisit(), new Map());
    // the second fell back to a blend, and the third was never heard
    expect(recap.links).toEqual([{ phrase: 'midnight', from: 'Song 1', into: 'Song 2' }]);
    expect(recapLines(recap, true)).toContain('Lyric link heard: “midnight”, from Song 1 into Song 2.');
  });

  it('counts a blend whose songs have left the mix without naming it', () => {
    heard(0);
    heard(7, { fromSongId: 70, intoSongId: 71 });
    const recap = recapOf(mix, blendsThisVisit(), new Map([['70>71', 1]]));
    expect(recap.blends).toBe(2);
    expect(recap.best).toBeNull();
  });
});

describe('the first-listen recap on Listen', () => {
  const player = () => new SetPlayer(() => mix, () => {});
  const at = (phase: NowState['phase'], from = player()): NowState => ({ ...from.state, phase, position: 1 });

  function recap(phase: NowState['phase'], more: { setView?: (view: never) => void; playing?: SetPlayer } = {}) {
    const playing = more.playing ?? player();
    const ui = (next: NowState['phase']) => <FirstListenRecap now={at(next, playing)} mix={mix} player={playing} setView={(more.setView ?? vi.fn()) as never} />;
    const view = render(ui(phase));
    return { ...view, to: (next: NowState['phase']) => view.rerender(ui(next)) };
  }

  it('shows nothing while the music plays, then recaps when it stops after a blend', () => {
    const view = recap('playing');
    heard(0);
    heard(1);
    expect(screen.queryByRole('status')).toBeNull();
    view.to('idle');
    const card = screen.getByRole('status', { name: 'Your first listen' });
    expect(card.tagName).toBe('ASIDE');
    expect(within(card).getByText('3 songs flowed into each other across 2 blends.')).toBeInTheDocument();
    // it interrupts nothing: no dialog, and focus stays where it was
    expect(document.querySelector('dialog, [role="dialog"], [aria-modal]')).toBeNull();
    expect(card.contains(document.activeElement)).toBe(false);
    expect(window.localStorage.getItem(FIRST_RECAP_KEY)).toBe('1');
  });

  it('never offers anything to buy', () => {
    const view = recap('playing');
    heard(0);
    view.to('idle');
    expect(screen.getByRole('status').textContent).not.toMatch(/upgrade|premium|plan\b|pay|price|£|subscribe|trial/i);
    expect(screen.getByRole('status').querySelector('a')).toBeNull();
  });

  it('waits for two blends before a pause counts as stopping, and Keep listening carries on', () => {
    const playing = player();
    const resume = vi.spyOn(playing, 'togglePause').mockResolvedValue(undefined as never);
    const view = recap('playing', { playing });
    heard(0);
    view.to('paused');
    expect(screen.queryByRole('status')).toBeNull();
    view.to('playing');
    heard(1);
    view.to('paused');
    fireEvent.click(within(screen.getByRole('status', { name: 'Your first listen' })).getByRole('button', { name: 'Keep listening' }));
    expect(resume).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('at the end of the mix offers another mix or this one again', () => {
    const playing = player();
    const again = vi.spyOn(playing, 'playFrom').mockResolvedValue(undefined as never);
    const setView = vi.fn();
    const view = recap('playing', { playing, setView });
    heard(0);
    view.to('idle');
    fireEvent.click(screen.getByRole('button', { name: 'Play this one again' }));
    expect(again).toHaveBeenCalledWith(0);
    expect(screen.queryByRole('status')).toBeNull();
    // closed by a press: stopping again in the same visit does not bring it back
    view.to('playing');
    view.to('idle');
    expect(screen.queryByRole('status')).toBeNull();
    expect(setView).not.toHaveBeenCalled();
  });

  it('Make another mix opens Make a Mix, and Close just closes it', () => {
    const setView = vi.fn();
    const view = recap('playing', { setView });
    heard(0);
    view.to('idle');
    fireEvent.click(screen.getByRole('button', { name: 'Make another mix' }));
    expect(setView).toHaveBeenCalledWith('Mixes');
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('steps aside when the music carries on from any control, and returns with the final numbers when the mix ends', () => {
    const view = recap('playing');
    heard(0);
    heard(1);
    view.to('paused');
    expect(screen.getByRole('status')).toHaveTextContent('across 2 blends');
    view.to('playing');
    expect(screen.queryByRole('status')).toBeNull();
    // a later pause says nothing again
    view.to('paused');
    expect(screen.queryByRole('status')).toBeNull();
    view.to('playing');
    heard(2);
    view.to('idle');
    expect(screen.getByRole('status', { name: 'Your first listen' })).toHaveTextContent('4 songs flowed into each other across 3 blends.');
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('a stop that turns straight into playing, as a new mix does, does not use the recap up', () => {
    const view = recap('playing');
    heard(0);
    view.to('idle');
    view.to('loading');
    view.to('playing');
    expect(screen.queryByRole('status')).toBeNull();
    heard(1);
    view.to('idle');
    expect(screen.getByRole('status')).toHaveTextContent('across 2 blends');
  });

  it('is never shown again on a later visit, to a device past its first blends, or with its flag off', () => {
    device({ [FIRST_RECAP_KEY]: '1' });
    let view = recap('playing');
    heard(0);
    view.to('idle');
    expect(screen.queryByRole('status')).toBeNull();
    view.unmount();

    device({ 'selecta.startedAMix': '1' });
    view = recap('playing');
    heard(0);
    view.to('idle');
    expect(screen.queryByRole('status')).toBeNull();
    view.unmount();

    device();
    setFlags({ 'listen.first_recap': false });
    view = recap('playing');
    heard(0);
    view.to('idle');
    expect(view.container.innerHTML).toBe('');
    expect(window.localStorage.getItem(FIRST_RECAP_KEY)).toBeNull();
  });

  it('says so when it is not the very first visit', () => {
    device({ [BLENDS_HEARD_KEY]: '1' });
    const view = recap('playing');
    heard(0);
    view.to('idle');
    expect(screen.getByRole('status', { name: 'Your listen so far' })).toBeInTheDocument();
  });

  it('nothing is shown when the music stops before any blend was heard', () => {
    const view = recap('playing');
    view.to('idle');
    view.to('paused');
    expect(screen.queryByRole('status')).toBeNull();
  });
});
