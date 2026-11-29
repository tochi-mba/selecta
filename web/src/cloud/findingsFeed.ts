import { useSyncExternalStore } from 'react';
import { flagOn } from '../flags';
import type { StoredSong } from '../media';
import type { SongFacts } from '../dsp/analysis/song';
import { fitFor, mergeFindings, songFinding, type Finding, type SongFinding } from '../views/findings';
import { songFacts } from './songFacts';
import type { ProfileRecord } from './tonalProfiles';

/** What this device has just measured, for the live findings list (T-20261126-7a23, flag
 * `library.live_findings`).
 *
 * The background profiler (tonalProfiles.ts) measures one song at a time in spare time and keeps
 * the result in this browser. Each time it finishes a song, the shell hands the song here; this
 * reads back what was really kept for it (its key profile, and its whole-song facts where
 * `cloud.device_analysis` measures them) and adds one line. A song that could not be read adds
 * nothing. Nothing is sent anywhere, nothing here runs while music plays (the profiler waits), and
 * there is no timer: a line appears when a measurement lands and at no other time.
 *
 * Findings carry song titles, so they belong to one workspace: another account signing in to the
 * same tab starts with an empty list (ADR-0469). */

/** How many measured songs are remembered to look for a pair whose keys fit. */
const REMEMBERED = 40;

type Profiles = { lookup?: (sha: string) => Promise<ProfileRecord | null>; records: () => Promise<ReadonlyMap<string, ProfileRecord>> };

const NONE: readonly Finding[] = Object.freeze([]);
let owner: string | null = null;
let showing: readonly Finding[] = NONE;
let recent: SongFinding[] = [];
const listeners = new Set<() => void>();

function publish(next: readonly Finding[]) {
  showing = next;
  for (const listener of Array.from(listeners)) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** The findings of this visit for one workspace, newest first. */
export function deviceFindings(workspaceId: string): readonly Finding[] {
  return owner === workspaceId ? showing : NONE;
}

export function useDeviceFindings(workspaceId: string): readonly Finding[] {
  return useSyncExternalStore(subscribe, () => deviceFindings(workspaceId), () => NONE);
}

/** A song's name as the member knows it: its tag, else its file's name without the extension. */
function titleOf(song: StoredSong): string {
  const file = song.ref.kind === 'handle' ? song.ref.handle.name : song.ref.name;
  return song.identity.title || file.replace(/\.[a-z0-9]{2,5}$/i, '');
}

/** The first chorus the analysis found, as a bar counted from one; null when it found none. */
function firstChorus(facts: SongFacts | null): number | null {
  const chorus = facts?.row?.sections.find((section) => section.label === 'chorus');
  return chorus ? chorus.start_bar + 1 : null;
}

/** The profiler finished this song: add what it really kept for it. `read` is the facts reader
 * (the device-wide derived store unless a test gives one). */
export async function noteSongMeasured(workspaceId: string, song: StoredSong, profiles: Profiles, read: (sha: string) => Promise<SongFacts | null> = songFacts): Promise<void> {
  if (!flagOn('library.live_findings')) return;
  const sha = song.identity.content_sha256;
  const [facts, record] = await Promise.all([
    flagOn('cloud.device_analysis') ? read(sha).catch(() => null) : Promise.resolve(null),
    (profiles.lookup ? profiles.lookup(sha) : profiles.records().then((all) => all.get(sha) ?? null)).catch(() => null),
  ]);
  const profile = record && 'profile' in record ? record.profile : null;
  const finding = songFinding({
    id: song.songId,
    title: titleOf(song),
    artist: song.identity.artist,
    bpm: facts?.row?.bpm ?? null,
    camelot: facts?.row?.camelot ?? profile?.camelot ?? null,
    chorusBar: firstChorus(facts),
  });
  if (!finding) return;
  if (owner !== workspaceId) {
    owner = workspaceId;
    showing = NONE;
    recent = [];
  }
  const fit = fitFor(finding, recent);
  recent = [finding, ...recent.filter((one) => one.songId !== finding.songId)].slice(0, REMEMBERED);
  publish(mergeFindings(showing, fit ? [fit, finding] : [finding]));
}

/** Forget the list (the shell closed, or a test starts over). */
export function clearDeviceFindings(): void {
  owner = null;
  recent = [];
  publish(NONE);
}
