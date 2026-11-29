import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { MixItem, SongDetail } from '../api';
import { noteHandoffHeard, resetHandoffHeard } from '../audio/handoffHeard';
import { setFlags } from '../flags';
import { SetPlayer } from '../player';
import { fakeBackend, status } from '../test/backend';
import { BLENDS_HEARD_KEY, FIRST_BLENDS_OPEN, resetFirstListenForTests, watchFirstListen } from './firstListen';
import { Now } from './Now';
import { whySentence, WhyThisTransition } from './WhyThisTransition';

const song = (id: number, more: Partial<MixItem> = {}): MixItem => ({ position: id - 1, song_id: id, artist: `Artist ${id}`, title: `Song ${id}`, duration: 200, bpm: 120, key: '8A', locked: false, seam: null, ...more });
const ready = (more: Partial<NonNullable<MixItem['seam']>['state']> = {}, settings: NonNullable<MixItem['seam']>['settings'] = { move: 'bass_swap_blend' }): MixItem['seam'] => ({ settings, state: { status: 'ready', key: 'k', passed: true, style: 'bass_swap_blend', label: 'Blend', ...more } });

const detail: SongDetail = { id: 1, artist: 'Artist 1', title: 'Song 1', duration: 200, bpm: 120, key: '8A', peaks: [], bar_times: [0, 8], beat_times: [0, 2, 4, 6], beats_per_bar: 4, sections: [], lines: [] };

function device(kept: Record<string, string> = {}) {
  window.localStorage.clear();
  for (const [key, value] of Object.entries(kept)) window.localStorage.setItem(key, value);
  resetHandoffHeard();
  resetFirstListenForTests();
  watchFirstListen();
}

beforeEach(() => device());
afterEach(() => {
  setFlags(null);
  resetFirstListenForTests();
  resetHandoffHeard();
  window.localStorage.clear();
});

describe('the reason in one sentence a person who has never mixed can follow (T-20261126-7a23)', () => {
  it('speaks of speed and key only from what was measured', () => {
    expect(whySentence(song(1), song(2, { seam: ready() }))).toBe('These two songs run at almost the same speed and are in keys that sound right together, so one can slide into the other.');
    expect(whySentence(song(1), song(2, { key: '3B', seam: ready() }))).toBe('These two songs run at almost the same speed, so the beat carries straight through.');
    expect(whySentence(song(1, { bpm: 90 }), song(2, { key: '9A', seam: ready() }))).toBe('These two songs are in keys that sound right together, so the change is easy on the ear.');
    // a song counted at double speed is the same speed to the ear
    expect(whySentence(song(1, { bpm: 60 }), song(2, { key: '3B', seam: ready() }))).toMatch(/almost the same speed/);
  });

  it('says what joins two songs that do not match, by the kind of move planned', () => {
    const far = (seam: MixItem['seam']) => whySentence(song(1, { bpm: 90 }), song(2, { key: '3B', seam }));
    expect(far(ready({ style: 'cut_on_one' }))).toBe('These two songs differ in speed and in key, so SelectaDJ joins them with a clean cut on the beat.');
    expect(far(ready({ style: 'echo_out' }))).toMatch(/joins them with an effect that lets the first song ring out\.$/);
    expect(far(ready({ style: 'made_up_move' }))).toMatch(/joins them with the move it rated best for the pair\.$/);
    expect(whySentence(song(1, { bpm: 90, key: null }), song(2, { seam: ready({ style: 'cut_on_one' }) }))).toBe('These two songs run at different speeds, so SelectaDJ joins them with a clean cut on the beat.');
    expect(whySentence(song(1, { bpm: null }), song(2, { key: '3B', seam: ready({ style: 'cut_on_one' }) }))).toBe('These two songs are in keys further apart, so SelectaDJ joins them with a clean cut on the beat.');
  });

  it('names shared words only for a finished word hand-off that did not fall back', () => {
    const words = ready({ style: 'word_blend' }, { move: 'word_blend', phrase: 'midnight' });
    expect(whySentence(song(1), song(2, { seam: words }))).toBe('Both songs sing “midnight”, so one hands over to the other on those words.');
    const fellBack = ready({ style: 'bass_swap_blend', fell_back: true }, { move: 'word_blend', phrase: 'midnight' });
    expect(whySentence(song(1), song(2, { seam: fellBack }))).not.toMatch(/midnight/);
    const planned = ready({ status: 'queued', style: 'word_blend' }, { move: 'word_blend', phrase: 'midnight' });
    expect(whySentence(song(1), song(2, { seam: planned }))).not.toMatch(/midnight/);
  });

  it('with nothing measured says how the blend is made and claims nothing else', () => {
    const live: MixItem['seam'] = { settings: { move: 'blend' }, state: { status: 'none', key: 'r:1', label: 'Browser blend', why: 'Worked out in your browser as the mix plays.' } };
    expect(whySentence(song(1, { bpm: null, key: null }), song(2, { bpm: null, key: null, seam: live }))).toBe('SelectaDJ listens to both songs as they play and works this blend out from how they sound.');
    expect(whySentence(undefined, song(2, { seam: ready() }))).toBe('SelectaDJ chose this move from what it measured in both songs.');
  });

  it('never writes an em dash', () => {
    const all = [whySentence(song(1), song(2, { seam: ready() })), whySentence(song(1, { bpm: 90 }), song(2, { key: '3B', seam: ready() })), whySentence(undefined, song(2, { seam: ready() }))];
    for (const sentence of all) expect(sentence).not.toContain(String.fromCharCode(0x2014));
  });
});

describe('Why this transition, folded and open', () => {
  const seam = ready({ why: 'Close in tempo and key', tried: [{ move: 'cut_on_one', why: 'the bars did not line up' }], checks: [{ name: 'beat', passed: true, text: 'The beats line up', value: '' }] });

  it('folded, it is what it always was, with no empty line when nothing was measured', () => {
    const { container, rerender } = render(<WhyThisTransition from={song(1)} into={song(2, { seam })} names={{ cut_on_one: 'Cut' }} />);
    const why = container.querySelector('details.why') as HTMLDetailsElement;
    expect(why.open).toBe(false);
    expect(why.hasAttribute('data-first-blends')).toBe(false);
    expect(within(why).getByText('Close in tempo and key')).toBeInTheDocument();
    expect(within(why).getByText('120 → 120 BPM · 8A → 8A')).toBeInTheDocument();
    expect(within(why).getByText('Cut: the bars did not line up')).toBeInTheDocument();
    expect(within(why).queryByText(/almost the same speed/)).toBeNull();
    expect(container.querySelectorAll('details')).toHaveLength(1);
    rerender(<WhyThisTransition from={song(1, { bpm: null, key: null })} into={song(2, { bpm: null, key: null, seam: ready() })} names={{}} />);
    expect([...container.querySelectorAll('p')].filter((line) => !line.textContent)).toEqual([]);
  });

  it('for the first blends it is open, leads with the plain sentence and keeps the detail one press away', () => {
    const { container } = render(<WhyThisTransition from={song(1)} into={song(2, { seam })} names={{ cut_on_one: 'Cut' }} firstBlends />);
    const why = container.querySelector('details.why') as HTMLDetailsElement;
    expect(why.open).toBe(true);
    const lines = [...why.querySelectorAll(':scope > p')].map((line) => line.textContent);
    expect(lines[0]).toMatch(/^These two songs run at almost the same speed/);
    expect(lines).toContain('120 → 120 BPM · 8A → 8A');
    expect(lines).toContain('Close in tempo and key');
    const more = why.querySelector('details.why-more') as HTMLDetailsElement;
    expect(more.open).toBe(false);
    expect(within(more).getByText('What else was tried and measured')).toBeInTheDocument();
    expect(within(more).getByText('The beats line up')).toBeInTheDocument();
    // the summary is a real control: it folds with a press and with the keyboard's own toggle
    why.open = false;
    fireEvent(why, new Event('toggle'));
    expect(why.open).toBe(false);
  });

  it('draws nothing for the first song, which nothing leads into', () => {
    const { container } = render(<WhyThisTransition into={song(1)} names={{}} firstBlends />);
    expect(container.innerHTML).toBe('');
  });
});

describe('on Listen, open for a device’s first three blends', () => {
  const mix = [song(1), song(2, { seam: ready({ why: 'Close in tempo and key' }) })];
  const heard = () => act(() => { noteHandoffHeard({ fromIndex: 0, intoIndex: 1, fromSongId: 1, intoSongId: 2, seamKey: 'k' }); });

  function listen() {
    fakeBackend({ 'GET /songs/1': detail });
    const player = new SetPlayer(() => mix, () => {});
    return render(
      <Now status={status()} mix={mix} mixName="Test mix" canUndo={false} refreshMix={() => {}} setMixData={() => {}} refreshStatus={() => {}}
        player={player} now={{ ...player.state, phase: 'playing', position: 0, songTime: 2, duration: 200 }}
        setView={() => {}} notify={() => {}} stage={false} toggleStage={() => {}} />,
    );
  }

  it('sits open under Up Next, then folds away into DJ controls after the third blend heard', async () => {
    const { container } = listen();
    await screen.findAllByText('Song 2');
    const open = container.querySelector('.next-up details.why') as HTMLDetailsElement;
    expect(open.open).toBe(true);
    expect(open).toHaveTextContent('These two songs run at almost the same speed');
    expect(container.querySelector('.dj-controls details.why')).toBeNull();
    for (let blend = 0; blend < FIRST_BLENDS_OPEN - 1; blend += 1) heard();
    expect(container.querySelector('.next-up details.why')).not.toBeNull();
    heard();
    expect(window.localStorage.getItem(BLENDS_HEARD_KEY)).toBe(String(FIRST_BLENDS_OPEN));
    expect(container.querySelector('.next-up details.why')).toBeNull();
    const folded = container.querySelector('.dj-controls details.why') as HTMLDetailsElement;
    expect(folded.open).toBe(false);
    expect(within(folded).queryByText(/almost the same speed/)).toBeNull();
  });

  it('is folded in DJ controls from the start on a device past its first blends', async () => {
    device({ 'selecta.startedAMix': '1' });
    const { container } = listen();
    await screen.findAllByText('Song 2');
    expect(container.querySelector('.next-up details.why')).toBeNull();
    expect((container.querySelector('.dj-controls details.why') as HTMLDetailsElement).open).toBe(false);
  });

  it('with listen.why_first_blends off it is exactly as before', async () => {
    setFlags({ 'listen.why_first_blends': false });
    const { container } = listen();
    await screen.findAllByText('Song 2');
    expect(container.querySelector('.next-up details.why')).toBeNull();
    const folded = container.querySelector('.dj-controls details.why') as HTMLDetailsElement;
    expect(folded.open).toBe(false);
    expect(folded.hasAttribute('data-first-blends')).toBe(false);
    expect(container.querySelectorAll('details.why')).toHaveLength(1);
  });

  it('with Why this transition off nothing is shown anywhere', async () => {
    setFlags({ 'listen.why_transition': false });
    const { container } = listen();
    await screen.findAllByText('Song 2');
    expect(container.querySelector('details.why')).toBeNull();
  });
});
