import { bytesSha256 } from './identity';
import { cacheRead, MediaStore, readSongBytes } from './store';
import { TAGS_READ } from './tags';

// The engine's media resolver (ADR-0458 with ADR-0457).
//
// The playback engine asks for a song's bytes by catalogue id and gets either the bytes or an
// honest null, which it shows as unavailable_here. Order of truth: a file handed over this
// visit, then the stored handle (only while its permission still holds), then cached bytes.
// A revoked permission or a vanished file is null, never a crash or a silent skip; the
// re-authorisation flow is how it comes back.

/** Where a song's bytes come from: this device's own file, or the account's hosted copy. */
export type MusicSource = 'device' | 'hosted';

export type ResolvedTrack = {
  id: number;
  /** Fetches the bytes when the engine actually wants them; resolving stays cheap. */
  data: () => Promise<ArrayBuffer>;
  /** Which path answered; device when absent (the plain device resolver). */
  source?: MusicSource;
  /** The file on this device that answered: its catalogue song id (a version's own id when the
   * song has several) and the content hash its bytes are checked against before they play.
   * `proven`: this workspace has proven that hash from the bytes (imported by reading them, or
   * checked since, as `provenHashes`), so derived data shared by it may be read before they play;
   * a remembered fingerprint or a file found changed proves nothing yet (ADR-0469). */
  held?: { songId: number; sha: string; proven?: boolean };
  /** cloud.studio_seams: the linear gain this song must play at, the one its transition from the
   * cloud was made at. Absent everywhere else: the engine measures the song itself. */
  level?: number;
};

/** The contract injected into the engine: null means unavailable on this device right now. */
export type MediaResolver = (songId: number) => Promise<ResolvedTrack | null>;

/** Told whether a song's exact registered bytes could be read here (true) or not (false), so the
 * shell can keep the catalogue's device availability honest without a separate sweep. */
export type AvailabilityObserver = (songId: number, present: boolean, why?: 'changed' | 'permission' | 'missing') => void;

const VERIFIED_HANDLES = new Set<string>();
const MAX_VERIFIED_HANDLES = 2000;

export function makeResolver(
  store: MediaStore,
  cache: (key: string) => Promise<ArrayBuffer | null> = cacheRead,
  onAvailability?: AvailabilityObserver,
  /** `cloud.content_cache` (ADR-0469): on, cached bytes are found by content hash, so the same
   * song reuses one entry whatever workspace or title registered it; off, by workspace. */
  options: {
    sharedCache?: boolean;
    /** lucy.cloud_tags: told once a song's own file has opened and played as itself, while its
     * tags were read by an older reader, so its genre and year can be read from that file. */
    onFileOpened?: (songId: number, file: File) => void;
  } = {},
): MediaResolver {
  const opened = (songId: number, file: File, song: { tagsRead?: number } | null | undefined) => {
    if (options.onFileOpened && (song?.tagsRead ?? 0) < TAGS_READ) options.onFileOpened(songId, file);
  };
  const scope = { workspaceId: store.workspaceId, shared: options.sharedCache === true };
  return async (songId) => {
    const session = store.sessionFile(songId);
    const song = await store.get(songId);
    const held = song
      ? { held: { songId, sha: song.identity.content_sha256, proven: !song.fingerprint && song.availabilityIssue !== 'changed' } }
      : {};
    if (session) {
      // A song whose hash came from the fingerprint memo is checked once against the bytes
      // before they first play (ADR-0469 memo rule); a picked file this import hashed itself is not.
      if (song?.fingerprint !== 'remembered') {
        return { id: songId, ...held, data: async () => { const bytes = await session.arrayBuffer(); opened(songId, session, song); return bytes; } };
      }
      return {
        id: songId,
        ...held,
        data: async () => {
          const bytes = await session.arrayBuffer();
          if (await bytesSha256(bytes) !== song.identity.content_sha256) {
            await store.markChanged(songId);
            onAvailability?.(songId, false, 'changed');
            throw new Error('This song’s file has changed since it was connected, so SelectaDJ will not play it as this song.');
          }
          await store.confirmFingerprint(songId);
          opened(songId, session, song);
          return bytes;
        },
      };
    }
    if (song?.ref.kind === 'handle') {
      const handle = song.ref.handle;
      try {
        // Open the file now, so a revoked permission or a moved file turns into null here
        // instead of an error deep inside the engine's decode. queryPermission is not asked
        // first: Chromium answers "prompt" for files under a granted folder that open fine.
        const file = await handle.getFile();
        const expected = song.identity.content_sha256;
        return {
          id: songId,
          ...held,
          data: async () => {
            // The bytes are read for decoding anyway; hashing them proves they are still the
            // song the catalogue registered, so a file edited in place never plays as it.
            // Cache verified (name, size, lastModified, sha) per session so replays don't re-hash.
            const bytes = await file.arrayBuffer();
            const memoKey = `${file.name}:${file.size}:${file.lastModified}:${expected}`;
            if (!VERIFIED_HANDLES.has(memoKey)) {
              const digest = await bytesSha256(bytes);
              if (digest !== expected) {
                await store.markChanged(songId);
                onAvailability?.(songId, false, 'changed');
                throw new Error('This song’s file has changed since it was connected, so SelectaDJ will not play it as this song.');
              }
              if (VERIFIED_HANDLES.size >= MAX_VERIFIED_HANDLES) VERIFIED_HANDLES.clear();
              VERIFIED_HANDLES.add(memoKey);
            }
            if (song.availabilityIssue === 'changed') await store.clearChanged(songId);
            if (song.fingerprint) await store.confirmFingerprint(songId);
            onAvailability?.(songId, true);
            opened(songId, file, song);
            return bytes;
          },
        };
      } catch (problem) {
        // The handle lapsed or the file moved: fall through to the cache, then to an honest null.
        // A failed open is a lapse (permission, or a missing file), never a changed file: only a
        // verified byte mismatch above is 'changed'.
        onAvailability?.(songId, false, (problem as DOMException | null)?.name === 'NotAllowedError' ? 'permission' : 'missing');
      }
    }
    // The cache is keyed by the hash this device computed when it imported the file (never a
    // server-supplied one), and a hit is re-hashed before use, so shared bytes are always the
    // registered song.
    // A remembered hash is not yet proven, so it never names shared cached bytes.
    const bytes = song ? await readSongBytes(song, song.fingerprint ? { ...scope, shared: false } : scope, cache) : null;
    if (bytes) return { id: songId, ...held, data: async () => bytes };
    return null;
  };
}

/** Resolve the track at a position in a programme (the recipe's ordered song ids). Out of
 * range resolves to null, same as any other unavailable track. */
export async function resolveByIndex(resolve: MediaResolver, programme: number[], index: number): Promise<ResolvedTrack | null> {
  const songId = programme[index];
  return songId === undefined ? null : resolve(songId);
}

// Coexistence precedence (ADR-0465, BF-0465-03).
//
// A grandfathered account holds both kinds of music. Each track in a programme resolves on the
// playing device first (the device resolver above), and only where the device lacks the file
// falls back to the account's hosted copy (cloud.stored_media playback-url routes, injected as
// `hosted` so this layer never learns about the Cloud API). Every answer is written to the
// source book, so each queue item can show where it plays from, and a track neither path can
// play is recorded with its reason instead of stalling silently.

/** What the queue shows for one song: where it plays from, or why it cannot play. */
export type SourceEntry =
  | { source: MusicSource }
  | { source: 'unavailable'; reason: string };

export type SourceBook = {
  get(songId: number): SourceEntry | undefined;
  set(songId: number, entry: SourceEntry): void;
  /** Every entry, by song id. */
  all(): ReadonlyMap<number, SourceEntry>;
  subscribe(watch: () => void): () => void;
};

export function makeSourceBook(): SourceBook {
  const entries = new Map<number, SourceEntry>();
  const watchers = new Set<() => void>();
  return {
    get: (songId) => entries.get(songId),
    set(songId, entry) {
      const before = entries.get(songId);
      if (before && JSON.stringify(before) === JSON.stringify(entry)) return;
      entries.set(songId, entry);
      for (const watch of watchers) watch();
    },
    all: () => entries,
    subscribe(watch) {
      watchers.add(watch);
      return () => { watchers.delete(watch); };
    },
  };
}

export const NOT_ON_DEVICE = 'This song is not on this device, and it is not in your cloud library to play instead.';
export const NOT_ANYWHERE = 'This song is not on this device right now.';

/** Device first, hosted fallback. Without `hosted` (an account with no hosted media, or
 * `cloud.stored_media` off) it is the device resolver with its answers recorded. */
export function makeCoexistingResolver(options: {
  device: MediaResolver;
  hosted?: MediaResolver | null;
  book?: SourceBook;
}): MediaResolver {
  const book = options.book;
  return async (songId) => {
    let deviceProblem = '';
    try {
      const found = await options.device(songId);
      if (found) {
        book?.set(songId, { source: 'device' });
        return { ...found, source: 'device' };
      }
    } catch (error) {
      deviceProblem = (error as Error | null)?.message ?? '';
    }
    if (options.hosted) {
      try {
        const found = await options.hosted(songId);
        if (found) {
          book?.set(songId, { source: 'hosted' });
          return { ...found, source: 'hosted' };
        }
      } catch {
        // a hosted copy that cannot be reached is the same honest null as a missing one
      }
      book?.set(songId, { source: 'unavailable', reason: NOT_ON_DEVICE });
      return null;
    }
    book?.set(songId, { source: 'unavailable', reason: deviceProblem || NOT_ANYWHERE });
    return null;
  };
}
