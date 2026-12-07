// Genre and year for songs this browser sent before it read them (lucy.cloud_tags).
//
// Until December 2026 the importer read only title, artist and album, so a library connected from
// a device reached the account with no genre at all, and Lucy could not tell dance from drill. A
// watched folder's check reads those songs' tags once more (the metadata regions only, never the
// audio) and sends what they say as `fill_only` registrations: the account fills a song's blank
// genre and year and changes nothing else, so a corrected title is never undone. Each song read is
// marked with the reader's version, found or not, so it is read once.

import type { Request } from '../api';
import { warnFailed } from '../errors';
import { breathe } from './breathe';
import { assertNoPath } from './identity';
import type { FileFacts } from './folderCheck';
import { postJson } from './importer';
import type { MediaStore, StoredSong } from './store';
import { readFileTags, TAGS_READ } from './tags';

/** Files read again in one folder check at most, so a check stays short; the rest go next time. */
const FILL_PER_CHECK = 400;
const BATCH = 100;

type Filled = { content_sha256: string; title: string; artist: string; genre?: string; release_year?: number; fill_only: true };

/** This folder's songs whose file was last read by an older tag reader, with the file as it is
 * now (unchanged since it was registered: a changed file is the importer's to read). */
export function waitingForTags(songs: readonly StoredSong[], folderId: string, facts: readonly FileFacts[]): { song: StoredSong; fact: FileFacts }[] {
  const byPath = new Map(facts.map((fact) => [fact.path, fact] as const));
  const found: { song: StoredSong; fact: FileFacts }[] = [];
  for (const song of songs) {
    if ((song.tagsRead ?? 0) >= TAGS_READ) continue;
    const place = song.sources?.find((one) => one.folderId === folderId && byPath.get(one.path)?.size === one.size && byPath.get(one.path)?.modified === one.modified);
    if (place) found.push({ song, fact: byPath.get(place.path)! });
  }
  return found;
}

/** Read the waiting songs' tags and send the genre and year they carry. Returns how many songs
 * were read. Quiet: a failure stops here and the rest wait for the next check. */
export async function fillTags(request: Request, store: MediaStore, folderId: string, facts: readonly FileFacts[], signal?: AbortSignal): Promise<number> {
  const waiting = waitingForTags(await store.all(), folderId, facts).slice(0, FILL_PER_CHECK);
  let read = 0;
  for (let start = 0; start < waiting.length; start += BATCH) {
    const filled: Filled[] = [];
    const marked: StoredSong[] = [];
    for (const { song, fact } of waiting.slice(start, start + BATCH)) {
      if (signal?.aborted) return read;
      try {
        const tags = await readFileTags(await fact.handle.getFile());
        if (tags?.genre || tags?.year) {
          filled.push({
            content_sha256: song.identity.content_sha256, title: song.identity.title, artist: song.identity.artist,
            ...(tags.genre ? { genre: tags.genre } : {}), ...(tags.year ? { release_year: tags.year } : {}), fill_only: true,
          });
        }
        marked.push(song);
      } catch {
        // unreadable just now (moved, locked): it is read again next check
      }
      await breathe();
    }
    try {
      if (filled.length) {
        const payload = { songs: filled };
        assertNoPath(payload);
        await postJson(request, '/api/local-media/songs', payload);
      }
    } catch {
      return read;
    }
    for (const song of marked) {
      const now = await store.get(song.songId);
      if (now) await store.put({ ...now, tagsRead: TAGS_READ });
    }
    read += marked.length;
  }
  return read;
}

/** A song read by an older tag reader that is not in a watched folder (a loose file, a plain
 * folder pick) can only be read again when its file is open on this device anyway: when it plays.
 * Its tags are read from the file already open and the genre and year it carries are sent the
 * same fill-only way. Quiet: a failure leaves it for its next play. */
export async function fillTagsFromFile(request: Request, store: MediaStore, songId: number, file: File): Promise<boolean> {
  const song = await store.get(songId);
  if (!song || (song.tagsRead ?? 0) >= TAGS_READ) return false;
  try {
    const tags = await readFileTags(file);
    if (tags?.genre || tags?.year) {
      const payload = { songs: [{
        content_sha256: song.identity.content_sha256, title: song.identity.title, artist: song.identity.artist,
        ...(tags.genre ? { genre: tags.genre } : {}), ...(tags.year ? { release_year: tags.year } : {}), fill_only: true as const,
      } satisfies Filled] };
      assertNoPath(payload);
      await postJson(request, '/api/local-media/songs', payload);
    }
    const now = await store.get(songId);
    if (now) await store.put({ ...now, tagsRead: TAGS_READ });
    return true;
  } catch (error) {
    warnFailed('filling song tags', error);
    return false;
  }
}
