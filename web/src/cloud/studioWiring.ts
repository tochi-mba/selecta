import type { Request } from '../api';
import type { SongFacts } from '../dsp/analysis/song';
import type { StemSet } from '../dsp/stems';
import { LEAVE_AFTER_SECONDS } from '../dsp/seams';
import { SeamRenderer } from '../dsp/workers/renderSpawn';
import { accountMeasured, askWithin } from './accountFacts';
import { createClipStore } from './clipStore';
import { feelFor } from './mixFeel';
import { pairVerdicts } from './pairVerdicts';
import { DeviceStudio, type Asker, type CandidatesAnswer, type StudioSong, type VarietyContext } from './deviceStudio';
import { reportSeam } from './seamReports';
import { songFacts } from './songFacts';
import { studioStems } from './studioStems';

/** The device studio as the shell's player wires it (cloud.device_render): the planner's answers
 * from the account, songs decoded by the playing speaker, one render worker, clips kept on the
 * device. The only requests are the planning routes and, with cloud.brain on, a report of each
 * clip made (its facts, length and hash); no audio and no clip ever leaves the device
 * (deviceToAccount.egress.test.ts). */

/** Options sent with their scripts: the rule renders at most five takes (cloud-planning.md). */
const STUDIO_SCRIPTS = 8;
/** One planning request may take this long; the seam is prepared minutes ahead. */
const PLANNING_WITHIN_MS = 20_000;

type StudioWiring = {
  request: Request;
  workspaceId: string;
  /** The decoded song at a mix position, from the speaker that will play it. */
  decodedAt(index: number): Promise<AudioBuffer | null>;
  level(buffer: AudioBuffer): Promise<number>;
  facts?(sha: string): Promise<SongFacts | null>;
  /** A song by catalogue id when its file is on this device: the file's hash and its decode, the
   * speaker's own. For a request's transitions, whose song is not in the mix yet. */
  songHere?(songId: number): Promise<{ song: StudioSong; decoded(): Promise<AudioBuffer | null>; data(): Promise<ArrayBuffer> } | null>;
  /** The stems the player split ahead for a song's last or first stretch, from the cache only,
   * so every take's audit hears who sings (studioStems.ts). */
  aheadStems?(songId: number, part: 'tail' | 'head'): Promise<StemSet | null>;
  /** Where the song at a position would end in the mix if every song played whole, in seconds
   * (planner.mix_variety's clock); null when not known. */
  mixSecond?(index: number): number | null;
};

// the account's request for each workspace whose player made a studio, so the Listening Room can
// hear the planner's choices without being handed the account by the shell
const access = new Map<string, Request>();
export const planningAccess = (workspaceId: string): Request | null => access.get(workspaceId) ?? null;

// the studio of each workspace's player, so the requests adapter can ask it for a request's
// transitions (T-20261126-a246) and the Activity drawer can show its work (T-20261126-36c7)
type Kept = { studio: DeviceStudio; songHere: StudioWiring['songHere'] };
const studios = new Map<string, Kept>();
export const studioOf = (workspaceId: string): DeviceStudio | null => studios.get(workspaceId)?.studio ?? null;
/** The player's way to a song on this device by catalogue id, for the export (T-20261126-96d3). */
export const songsHere = (workspaceId: string): StudioWiring['songHere'] | null => studios.get(workspaceId)?.songHere ?? null;
/** Subscribed to by the Activity drawer, told when a player makes or ends its studio. */
const studioListeners = new Set<() => void>();
export function onStudios(listener: () => void): () => void {
  studioListeners.add(listener);
  return () => { studioListeners.delete(listener); };
}
const studiosChanged = () => { for (const listener of [...studioListeners]) listener(); };

/** Ask this workspace's studio to make the transitions a waiting request's placement needs,
 * pairs of catalogue song ids. Songs whose file is not on this device are skipped: another device
 * makes its own. Returns how many pairs it could ask for. */
export async function prepareRequestSeams(workspaceId: string, pairs: readonly { a: number; b: number }[], asker: Asker = 'requests'): Promise<number> {
  const kept = studios.get(workspaceId);
  if (!kept?.songHere) return 0;
  const ids = [...new Set(pairs.flatMap((pair) => [pair.a, pair.b]))];
  const found = new Map<number, StudioSong>();
  await Promise.all(ids.map(async (id) => {
    const here = await kept.songHere!(id).catch(() => null); // a song not held here is left out of the studio
    if (here) found.set(id, here.song);
  }));
  const asked = pairs.flatMap((pair) => {
    const a = found.get(pair.a);
    const b = found.get(pair.b);
    return a && b ? [{ a, b }] : [];
  });
  if (studios.get(workspaceId) === kept) kept.studio.prepareFor(asked, asker);
  return asked.length;
}

/** The two planning requests the studio makes: song ids, the settle rule (or the previous seam's
 * end), an index, the feel the pair's mix was made with (mixFeel.ts) and the moves the member rated
 * for the pair (pairVerdicts.ts), no more. */
export function planningCalls(request: Request, workspaceId?: string) {
  const post = <T,>(path: string, body: unknown) => askWithin<T>(request, path, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
  }, PLANNING_WITHIN_MS);
  // the same feel for a pair's options and for one more script, so the list stays the same list
  const feel = (a: number, b: number) => {
    const language = workspaceId ? feelFor(workspaceId, a, b) : null;
    return language ? { language } : {};
  };
  return {
    // leave_after: the settle rule, or the previous seam's end when the first answer started
    // inside it (studioLeave.ts, the browser half of audit C1)
    // the member's Good and Bad for the pair's moves (pairVerdicts.ts, audit D13), the same for an
    // answer and its scripts
    candidates: async (a: number, b: number, variety?: VarietyContext, leaveAfter?: number) => post<CandidatesAnswer>('/planning/candidates', { a, b, leave_after: leaveAfter ?? LEAVE_AFTER_SECONDS, scripts: STUDIO_SCRIPTS, ...feel(a, b), ...(variety ?? {}), ...(await pairVerdicts(request, a, b)) }),
    script: async (a: number, b: number, index: number, fingerprint: string, variety?: VarietyContext, leaveAfter?: number) => (await post<{ script?: unknown }>('/planning/candidates/script', { a, b, leave_after: leaveAfter ?? LEAVE_AFTER_SECONDS, option: index, fingerprint, ...feel(a, b), ...(variety ?? {}), ...(await pairVerdicts(request, a, b)) }))?.script ?? null,
  };
}

export function makeDeviceStudio(wiring: StudioWiring): DeviceStudio {
  access.set(wiring.workspaceId, wiring.request);
  // the decode for each song a request needs, by its file's hash
  const decodes = new Map<string, () => Promise<AudioBuffer | null>>();
  const songHere = wiring.songHere && (async (songId: number) => {
    const here = await wiring.songHere!(songId);
    if (here) {
      decodes.set(here.song.sha, here.decoded);
      while (decodes.size > 16) decodes.delete(decodes.keys().next().value as string);
    }
    return here;
  });
  const renderer = new SeamRenderer();
  const factsOf = wiring.facts ?? ((sha: string) => songFacts(sha));
  const calls = planningCalls(wiring.request, wiring.workspaceId);
  // a mashup's or vocals out's stems are split on this device, never sent anywhere
  const stems = studioStems({ workspaceId: wiring.workspaceId, aheadStems: wiring.aheadStems });
  const studio = new DeviceStudio({
    candidates: calls.candidates,
    script: calls.script,
    measured: async (a: StudioSong, b: StudioSong) => {
      const [one, two] = await Promise.all([factsOf(a.sha), factsOf(b.sha)]);
      if (!one?.row || !two?.row) return false;
      const account = await accountMeasured(wiring.request, wiring.workspaceId);
      return account.has(a.songId) && account.has(b.songId);
    },
    audio: (index) => wiring.decodedAt(index),
    mixSecond: wiring.mixSecond,
    songAudio: wiring.songHere ? async (song) => (await decodes.get(song.sha)?.()) ?? null : undefined,
    level: (buffer) => wiring.level(buffer),
    // every window is cut for its call alone, so it is moved to the worker, never copied
    render: (script, sources, options) => renderer.render(script, sources, { signal: options.signal, timeoutMs: options.timeoutMs, vocalSpans: options.vocalSpans, owned: true }),
    store: createClipStore(),
    stems,
    log: import.meta.env.DEV ? (line) => console.info(line) : undefined,
    stop: () => {
      renderer.end();
      if (studios.get(wiring.workspaceId)?.studio === studio) {
        studios.delete(wiring.workspaceId);
        studiosChanged();
      }
    },
    // after the clip is in hand, off the path the music takes
    report: (pair, made, answer) => { setTimeout(() => void reportSeam(wiring.request, wiring.workspaceId, made, pair, answer), 0); },
  });
  // only the player's studio is kept: the Listening Room's own (no songHere) works for itself
  if (wiring.songHere) {
    studios.set(wiring.workspaceId, { studio, songHere });
    studiosChanged();
  }
  return studio;
}
