import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { MixItem } from '../api';
import { setFlags } from '../flags';
import type { HeardBlend } from './firstListen';
import { blendsInRoom, forgetRoomSpans, lastRoomClosed, mixRecapOf, noteRoomClosed, noteRoomOpen } from './mixRecap';
import { MixRecapCard, RECAP_TITLE, recapFacts } from './MixRecapCard';

const song = (position: number, song_id: number, bpm: number | null, key: string | null, title = `Song ${song_id}`): MixItem => ({
  position, song_id, artist: 'Artist', title, duration: 200, bpm, key, locked: false, seam: null,
});

const MIX: MixItem[] = [song(0, 11, 118, '8A', 'Opener'), song(1, 12, 122, '9A', 'Lift'), song(2, 13, 126.4, '3B', 'Peak'), song(3, 14, null, null, 'Unmeasured')];
const heard = (from: number, into: number): HeardBlend => ({ fromIndex: from, intoIndex: into, fromSongId: MIX[from].song_id, intoSongId: MIX[into].song_id });

describe('the mix recap counts only what was heard and measured', () => {
  it('is nothing with nothing heard', () => {
    expect(mixRecapOf(MIX, [])).toBeNull();
  });

  it('counts each blend once, the peak measured tempo, and the keys that sit together', () => {
    const recap = mixRecapOf(MIX, [heard(0, 1), heard(0, 1), heard(1, 2), heard(2, 3)])!;
    expect(recap.blends).toBe(3);
    expect(recap.songs).toBe(4);
    expect(recap.peak).toEqual({ bpm: 126.4, title: 'Peak' });
    // 8A to 9A sits together; 9A to 3B does not; 3B to an unmeasured key is not counted at all
    expect(recap.keyed).toBe(2);
    expect(recap.harmonic).toBe(1);
    expect(recap.guestLoves).toBeNull();
    expect(recap.tempos).toEqual([118, 122, 126.4]);
  });

  it('leaves out what was not measured, and takes a room’s loves only as a whole count', () => {
    const blind = [song(0, 1, null, null), song(1, 2, null, 'not a key')];
    const recap = mixRecapOf(blind, [{ fromIndex: 0, intoIndex: 1, fromSongId: 1, intoSongId: 2 }], { guestLoves: 7 })!;
    expect(recap.peak).toBeNull();
    expect(recap.keyed).toBe(0);
    expect(recap.guestLoves).toBe(7);
    expect(recapFacts(recap).map((fact) => fact.label)).toEqual(['Blends heard', 'Guest loves']);
    expect(mixRecapOf(blind, [{ fromIndex: 0, intoIndex: 1 }], { guestLoves: 2.5 })!.guestLoves).toBeNull();
    expect(mixRecapOf(blind, [{ fromIndex: 0, intoIndex: 1 }], { guestLoves: -1 })!.guestLoves).toBeNull();
  });
});

describe('the mix recap card', () => {
  it('shows the measured facts after a set, and never takes focus or plays sound', () => {
    const { container } = render(<MixRecapCard kind="set" mix={MIX} heard={[heard(0, 1), heard(1, 2)]} />);
    const card = screen.getByRole('region', { name: RECAP_TITLE.set });
    const facts = within(card).getAllByRole('term').map((term) => term.textContent);
    expect(facts).toEqual(['Blends heard', 'Peak tempo', 'Harmonic blends']);
    expect(card).toHaveTextContent('126 BPM');
    expect(card).toHaveTextContent('1 of 2');
    expect(card).not.toHaveTextContent(/Guest loves/);
    expect(card.contains(document.activeElement)).toBe(false);
    expect(container.querySelector('audio, video')).toBeNull();
    expect(container.querySelector('.dot-matrix')).toHaveAttribute('aria-hidden', 'true');
  });

  it('after a room adds the guests’ loves', () => {
    render(<MixRecapCard kind="room" mix={MIX} heard={[heard(0, 1)]} guestLoves={12} />);
    const card = screen.getByRole('region', { name: RECAP_TITLE.room });
    expect(card).toHaveTextContent('Guest loves');
    expect(card).toHaveTextContent('12');
  });

  it('draws nothing with no blend heard, or with listen.mix_recap off', () => {
    const { container, unmount } = render(<MixRecapCard kind="set" mix={MIX} heard={[]} />);
    expect(container).toBeEmptyDOMElement();
    unmount();
    setFlags({ 'listen.mix_recap': false });
    const off = render(<MixRecapCard kind="set" mix={MIX} heard={[heard(0, 1)]} />);
    expect(off.container).toBeEmptyDOMElement();
  });
});

describe('a room counts the blends heard while it was open (T-20261130-60e7)', () => {
  it('counts from when this visit saw it open until it closed, and nothing for a room it never saw', () => {
    forgetRoomSpans();
    const visit = [heard(0, 1), heard(1, 2), heard(2, 3)];
    expect(blendsInRoom('room-1', visit)).toEqual([]);
    noteRoomOpen('room-1', 1);
    expect(blendsInRoom('room-1', visit)).toEqual([heard(1, 2), heard(2, 3)]);
    noteRoomClosed('room-1', 2);
    expect(blendsInRoom('room-1', visit)).toEqual([heard(1, 2)]);
    expect(lastRoomClosed()).toBe('room-1');
    // seen open again (the shell came back while it was still open): it runs on from where it began
    noteRoomOpen('room-1', 3);
    expect(blendsInRoom('room-1', visit)).toEqual([heard(1, 2), heard(2, 3)]);
    // a room that closes without having been seen open is not the last one closed
    noteRoomClosed('room-2', 3);
    expect(lastRoomClosed()).toBe('room-1');
    forgetRoomSpans();
  });
});
