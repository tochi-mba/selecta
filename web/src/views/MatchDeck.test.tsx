import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AnswerBar, ChordPills, MatchDeckHead, shiftBadge, signedShift } from './MatchDeck';

/** The Match Deck card's shared parts (Harmonic matches on this computer and in Cloud). */
describe('the Match Deck card', () => {
  const a = { id: 3, title: 'Paper Moon', artist: 'Lena', camelot: '8A', bpm: 123.6 };
  const b = { id: 4, title: 'Glass Harbour', artist: 'Ode', camelot: '9A', bpm: null };

  it('shows each song with its key and its tempo, and the bars they share', () => {
    render(<MatchDeckHead a={a} b={b} bars={8} transpose={10} kind="Chord match" alive={false} />);
    const first = document.querySelector('[data-song="3"]') as HTMLElement;
    expect(within(first).getByText('Paper Moon')).toBeVisible();
    expect(within(first).getByText('8A')).toBeVisible();
    expect(within(first).getByText('124 BPM')).toBeVisible();
    const second = document.querySelector('[data-song="4"]') as HTMLElement;
    expect(within(second).getByText('9A')).toBeVisible();
    expect(second).not.toHaveTextContent('BPM');
    expect(screen.getByText('8 bars')).toBeInTheDocument();
    expect(screen.getByText('Move 2 semitones · 8 bars')).toHaveClass('discovery-shift-badge', 'subtle');
  });

  it('says how far a song moves in plain words, and never draws a badge for a key pair', () => {
    expect(signedShift(10)).toBe(-2);
    expect(signedShift(-3)).toBe(-3);
    expect(shiftBadge(0, 8)).toEqual({ tier: 'natural', words: 'Same key · 8 bars' });
    expect(shiftBadge(1, 8)).toEqual({ tier: 'subtle', words: 'Move 1 semitone · 8 bars' });
    expect(shiftBadge(9, 8)).toEqual({ tier: 'extended', words: 'Move 3 semitones · no singing there' });
    render(<MatchDeckHead a={a} b={b} bars={8} transpose={0} kind="Key match" badge={false} alive={false} />);
    expect(document.querySelector('.discovery-shift-badge')).toBeNull();
  });

  it('lights the chord of the bar playing, and only while it plays', () => {
    const { rerender } = render(<ChordPills chords={['Fm', 'Db', 'Ab', 'Eb']} bar={2} playing />);
    const strip = screen.getByRole('img', { name: 'The chords SelectaDJ heard: Fm, Db, Ab, Eb' });
    expect(strip.querySelectorAll('span.now')).toHaveLength(1);
    expect(strip.querySelector('span.now')).toHaveTextContent('Ab');
    expect(screen.getByText('Bar 3 of 4: Ab')).toBeInTheDocument();
    rerender(<ChordPills chords={['Fm', 'Db', 'Ab', 'Eb']} bar={2} playing={false} />);
    expect(strip.querySelector('span.now')).toBeNull();
    expect(screen.getByText('4 chord bars in this comparison.')).toBeInTheDocument();
  });

  it('answers Yes, Skip or No, and says a Yes pairs them in mixes where it does', () => {
    const answer = vi.fn(async () => undefined);
    const skip = vi.fn();
    const { rerender } = render(<AnswerBar a="Paper Moon" b="Glass Harbour" saving={false} shapes answer={answer} skip={skip} />);
    const group = screen.getByRole('group', { name: 'Do Paper Moon and Glass Harbour sound connected?' });
    expect(within(group).getAllByRole('button').map((button) => button.textContent)).toEqual(['Yes, pair in mixes', 'Skip', 'No']);
    fireEvent.click(within(group).getByRole('button', { name: 'Yes, pair in mixes' }));
    expect(answer).toHaveBeenCalledWith('approved');
    fireEvent.click(within(group).getByRole('button', { name: 'Skip' }));
    expect(skip).toHaveBeenCalledTimes(1);
    rerender(<AnswerBar a="Paper Moon" b="Glass Harbour" saving={false} shapes={false} answer={answer} />);
    expect(within(group).getAllByRole('button').map((button) => button.textContent)).toEqual(['Yes', 'No']);
    fireEvent.click(within(group).getByRole('button', { name: 'No' }));
    expect(answer).toHaveBeenLastCalledWith('rejected');
  });
});
