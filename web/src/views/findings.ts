import { camelotCompatible } from '../cloud/deviceMusicDiscoveries';

/** What SelectaDJ just measured, as short lines for the live list (T-20261126-7a23, flag
 * `library.live_findings`; docs/research/worth-paying-for.md 3.3, "showing the work").
 *
 * A finding is one real measurement: a song's tempo and key as the analysis stored them, a lyric
 * link the server returned, a harmonic match it kept, or two just-measured songs whose keys sit
 * together on the Camelot wheel and whose tempos are close. This file holds only pure code: what a
 * finding is, how it reads, and how a list of them grows. Nothing here waits, retries or guesses. */

export type SongFinding = { kind: 'song'; key: string; songId: number; title: string; artist?: string; bpm: number | null; camelot: string | null; chorusBar?: number | null };
export type LinkFinding = { kind: 'link'; key: string; phrase: string; from: string; into: string };
export type HarmonicFinding = { kind: 'harmonic'; key: string; from: string; into: string };
export type FitFinding = { kind: 'fit'; key: string; from: string; into: string; camelotA: string; camelotB: string };
export type Finding = SongFinding | LinkFinding | HarmonicFinding | FitFinding;

/** How many lines the list holds. Older ones leave as newer ones arrive. */
export const FINDINGS_SHOWN = 5;
/** The planner's own line for tempos that sit together (`planner_core.fit.CLOSE_TEMPO`). */
const CLOSE_TEMPO = 0.045;

const LABELS: Record<Finding['kind'], string> = {
  song: 'Measured',
  link: 'Lyric link',
  harmonic: 'Harmonic match',
  fit: 'Keys that fit',
};

export const findingLabel = (finding: Finding): string => LABELS[finding.kind];

/** A song's measurements as a few words: "124 BPM, key 8A, chorus at bar 33". */
export function measuredWords(finding: Pick<SongFinding, 'bpm' | 'camelot' | 'chorusBar'>): string {
  const parts: string[] = [];
  if (finding.bpm !== null && Number.isFinite(finding.bpm) && finding.bpm > 0) parts.push(`${Math.round(finding.bpm)} BPM`);
  if (finding.camelot) parts.push(`key ${finding.camelot}`);
  if (typeof finding.chorusBar === 'number' && finding.chorusBar > 0) parts.push(`chorus at bar ${finding.chorusBar}`);
  return parts.join(', ');
}

/** The finding after its label, as one plain line. */
export function findingWords(finding: Finding): string {
  if (finding.kind === 'song') return `${finding.title}: ${measuredWords(finding)}`;
  if (finding.kind === 'link') return `“${finding.phrase}”, from ${finding.from} to ${finding.into}`;
  if (finding.kind === 'harmonic') return `${finding.from} and ${finding.into} may share chords`;
  return `${finding.from} (${finding.camelotA}) and ${finding.into} (${finding.camelotB})`;
}

/** A song row as `/songs` answers it, or the same facts measured on this device. */
export type MeasuredSong = { id: number; title: string | null; artist?: string | null; bpm: number | null; camelot: string | null; chorusBar?: number | null };

/** A measured song as a finding, or null when nothing was measured for it (never a blank line). */
export function songFinding(song: MeasuredSong): SongFinding | null {
  const bpm = typeof song.bpm === 'number' && Number.isFinite(song.bpm) && song.bpm > 0 ? song.bpm : null;
  const camelot = song.camelot || null;
  if (!Number.isSafeInteger(song.id) || !song.title || (bpm === null && camelot === null)) return null;
  return { kind: 'song', key: `song:${song.id}`, songId: song.id, title: song.title, artist: song.artist ?? undefined, bpm, camelot, chorusBar: song.chorusBar ?? null };
}

const sameArtist = (one: SongFinding, other: SongFinding) => !!one.artist && !!other.artist && one.artist.trim().toLocaleLowerCase() === other.artist.trim().toLocaleLowerCase();

/** For a song just measured: one already-measured song by someone else whose key sits with it on
 * the Camelot wheel and whose tempo is within the planner's own "close" line. Both facts are the
 * stored measurements; a pair missing either is never offered. */
export function fitFor(fresh: SongFinding, known: readonly SongFinding[]): FitFinding | null {
  if (!fresh.camelot || fresh.bpm === null) return null;
  for (const other of known) {
    if (other.songId === fresh.songId || !other.camelot || other.bpm === null || sameArtist(fresh, other)) continue;
    if (!camelotCompatible(fresh.camelot, other.camelot)) continue;
    if (Math.abs(fresh.bpm / other.bpm - 1) > CLOSE_TEMPO) continue;
    const [low, high] = fresh.songId < other.songId ? [fresh, other] : [other, fresh];
    return { kind: 'fit', key: `fit:${low.songId}>${high.songId}`, from: other.title, into: fresh.title, camelotA: other.camelot, camelotB: fresh.camelot };
  }
  return null;
}

/** New findings joined to the ones showing: newest first, each once, never more than the list holds. */
export function mergeFindings(showing: readonly Finding[], fresh: readonly Finding[], most = FINDINGS_SHOWN): Finding[] {
  const seen = new Set<string>();
  const out: Finding[] = [];
  for (const finding of [...fresh, ...showing]) {
    if (seen.has(finding.key)) continue;
    seen.add(finding.key);
    out.push(finding);
  }
  return out.slice(0, most);
}

/** What a screen reader is told about findings that arrived since it was last told: one sentence
 * for the whole batch, however many there were. */
export function batchWords(fresh: readonly Finding[]): string {
  if (!fresh.length) return '';
  const latest = `${findingLabel(fresh[0])}: ${findingWords(fresh[0])}.`;
  return fresh.length === 1 ? latest : `${fresh.length} new findings in your music. Latest: ${latest}`;
}
