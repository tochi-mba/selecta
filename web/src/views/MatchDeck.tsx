import { countOf } from '../ui/format';
import '../styles/match-deck.css';
import { Action } from '../ui/controls';
import { CoverArt } from './CoverArt';

/** The Match Deck card's shared parts, for Harmonic matches on this computer (Links.tsx) and in
 * Cloud (BrowserHarmonicMatches.tsx): the pair with each song's key and tempo, the bars their
 * chords share and how far one is moved, the chord pills that light bar by bar while the audition
 * plays, and the Yes, Skip and No bar. Each page keeps its own audio and its own requests. */

type DeckSong = { id: number; title: string; artist: string; camelot?: string | null; bpm?: number | null };

/** A transposition as the fewest semitones up or down, as the audition plays it (chord_answers.signed). */
export function signedShift(transpose: number): number {
  const shift = ((Math.round(transpose) % 12) + 12) % 12;
  return shift > 6 ? shift - 12 : shift;
}

/** The badge beside the pair: how far the second song moves to meet the first, in plain words.
 * New suggestions move at most 2 semitones, or 3 where its shared bars have no singing
 * (src/selecta/discovery/chord_index.py `vocal_safe_shift`). */
export function shiftBadge(transpose: number, bars: number): { tier: 'natural' | 'subtle' | 'extended'; words: string } {
  const size = Math.abs(signedShift(transpose));
  if (size === 0) return { tier: 'natural', words: `Same key · ${bars} bars` };
  const semitones = `${countOf(size, 'semitone')}`;
  if (size <= 2) return { tier: 'subtle', words: `Move ${semitones} · ${bars} bars` };
  return { tier: 'extended', words: size === 3 ? `Move ${semitones} · no singing there` : `Move ${semitones}` };
}

function tempo(bpm?: number | null): string {
  return bpm && bpm > 0 ? `${Math.round(bpm)} BPM` : '';
}

function Side({ song, alive }: { song: DeckSong; alive: boolean }) {
  const speed = tempo(song.bpm);
  return (
    <div className="discovery-deck-song" data-song={song.id}>
      {alive && <CoverArt seed={song.id} songId={song.id} size="small" />}
      <div className="discovery-deck-meta">
        <strong className="discovery-deck-title" dir="auto">{song.title}</strong>
        <span className="hint" dir="auto">{song.artist}</span>
        {(song.camelot || speed) && (
          <span className="discovery-deck-facts">
            {song.camelot && <span className="discovery-key">{song.camelot}</span>}
            {speed && <span className="discovery-bpm">{speed}</span>}
          </span>
        )}
      </div>
    </div>
  );
}

/** The card's head: what kind of match, how far a song moves, and the two songs either side of
 * the bars they share. `badge` false for a key-profile pair, which plays both as recorded. */
export function MatchDeckHead({ a, b, bars, transpose, kind, badge = true, alive }: {
  a: DeckSong; b: DeckSong; bars: number; transpose: number; kind: string; badge?: boolean; alive: boolean;
}) {
  const shift = shiftBadge(transpose, bars);
  return (
    <>
      <div className="discovery-eyebrow">
        <p className="link-kind">{kind}</p>
        {badge && <span className={`discovery-shift-badge ${shift.tier}`}>{shift.words}</span>}
      </div>
      <div className="discovery-deck">
        <Side song={a} alive={alive} />
        <div className="discovery-deck-bridge" aria-hidden="true">
          <span className="discovery-deck-dots" />
          <span className="discovery-deck-pill">{bars} bars</span>
          <span className="discovery-deck-dots" />
        </div>
        <Side song={b} alive={alive} />
      </div>
    </>
  );
}

/** The chords SelectaDJ heard, one pill a bar, the bar playing now lit. Shown once the audition
 * is ready; before Hear the card only says how many bars the songs share. */
export function ChordPills({ chords, bar, playing }: { chords: readonly string[]; bar: number; playing: boolean }) {
  const now = playing && bar >= 0 && bar < chords.length ? bar : -1;
  return (
    <>
      <div className="chord-strip discovery-chords" role="img" aria-label={`The chords SelectaDJ heard: ${chords.join(', ')}`}>
        {chords.map((chord, index) => (
          <span key={index} className={index === now ? 'now' : ''} aria-current={index === now ? 'step' : undefined}>
            <span className="visually-hidden">Bar {index + 1}: </span>{chord}
          </span>
        ))}
      </div>
      <p className="hint chord-position" aria-live="off">
        {now >= 0 ? `Bar ${now + 1} of ${chords.length}: ${chords[now]}` : `${chords.length} chord bars in this comparison.`}
      </p>
    </>
  );
}

/** The answer: Yes (which, where answers shape mixes, says so), Skip while another pair waits,
 * and No. `answer` returns false when it couldn't be saved, so the button draws no tick. */
export function AnswerBar({ a, b, saving, shapes, answer, skip }: {
  a: string; b: string; saving: boolean; shapes: boolean;
  answer: (verdict: 'approved' | 'rejected') => Promise<unknown>;
  skip?: () => void;
}) {
  return (
    <div className="discovery-answer" role="group" aria-label={`Do ${a} and ${b} sound connected?`}>
      <span className="discovery-answer-ask">Hear a connection?</span>
      <Action className="discovery-yes" waiting={saving} run={() => answer('approved')}>{shapes ? 'Yes, pair in mixes' : 'Yes'}</Action>
      {skip && <button type="button" className="discovery-skip" aria-disabled={saving || undefined} onClick={() => { if (!saving) skip(); }}>Skip</button>}
      <Action className="discovery-no" waiting={saving} run={() => answer('rejected')}>No</Action>
    </div>
  );
}
