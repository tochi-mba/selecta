import type { MixItem } from '../api';
import type { NowState, SetPlayer } from '../player';
import { audioOwner } from './focus';
import { flagOn } from '../flags';
import { peekArtUrl } from '../media/artStore';
import { ANSWER_TTL_MS, onCatalogCoverChange, peekCatalogCover } from '../media/catalogArt';
import { coverForSong, type LadderCover } from '../media/coverLadder';
import { heardClock, seekSecond } from '../engine/playMap';

/** The playing song's cover for the system controls and the lock screen (ADR-0478 FL-0478-05),
 * through the same ladder as every cover on the page (media/coverLadder.ts): the file's own picture
 * kept on this device, the one the local app's server reads from the file, then SelectaDJ's own
 * catalogue. Only ever a local `blob:` URL or our own origin's, never a third party's. The metadata
 * is set at once without it; when the cover is found, the metadata is set again, only if the same
 * song is still the one described. */
let artFor: { songId: number; cover: LadderCover | null; at?: number } | null = null;
let artLooking: number | null = null;
/** What the lock screen describes now, so a catalogue cover hidden mid-song can be taken off it. */
let described: { session: MediaSession; songId: number; init: MediaMetadataInit } | null = null;
let unwatch: (() => void) | null = null;

/** T-20261125-cb9d: when the catalogue's answer for the playing song changes (a cover staff hid,
 * an image that no longer loads, a cover chosen), a catalogue cover, or no cover, is replaced at
 * once rather than at the next song. A picture from the file itself always wins and stays. */
function watchCatalog(): void {
  if (unwatch) return;
  unwatch = onCatalogCoverChange((songId) => {
    if (!described || described.songId !== songId || artFor?.songId !== songId) return;
    const was = artFor.cover;
    if (was && !was.catalog) return;
    const now = peekCatalogCover(songId);
    if (now === undefined || (now?.url ?? null) === (was?.src ?? null)) return;
    artFor = { songId, cover: now ? { src: now.url, hue: now.hue, catalog: true } : null, at: Date.now() };
    const { session, init } = described;
    if (typeof MediaMetadata === 'undefined') return;
    const current = session.metadata;
    if (!current || current.title !== init.title || current.artist !== init.artist) return;
    try {
      session.metadata = new MediaMetadata({ ...init, ...(artFor.cover ? { artwork: imagesOf(artFor.cover) } : {}) });
    } catch {
      // artwork is optional and never stops playback
    }
  });
}

function imagesOf(cover: LadderCover): MediaImage[] {
  // a picture kept on this device is made at 512 pixels; any other is the size its source chose
  return [{ src: cover.src, ...(cover.sha ? { sizes: '512x512' } : {}), ...(cover.type ? { type: cover.type } : {}) }];
}

function artworkFor(session: MediaSession, songId: number, init: MediaMetadataInit): MediaImage[] | undefined {
  if (!flagOn('library.art_embedded') && !flagOn('library.art_lookup')) return undefined;
  described = { session, songId, init };
  if (flagOn('library.art_lookup')) watchCatalog();
  let shown: MediaImage[] | undefined;
  if (artFor?.songId === songId) {
    const { cover } = artFor;
    // a catalogue answer is read again once it is old, as the covers on the page are, so a long
    // song (or one left paused) never keeps a cover staff hid since; it shows until the answer
    const old = (!cover || cover.catalog) && Date.now() - (artFor.at ?? 0) >= ANSWER_TTL_MS;
    // a device URL the page's small cache has since revoked is looked up again, never handed out stale
    if (cover && cover.sha && peekArtUrl(cover.sha, 'large') !== cover.src) artFor = null;
    else if (!old) return cover ? imagesOf(cover) : undefined;
    else shown = cover ? imagesOf(cover) : undefined;
  }
  if (artLooking !== songId) {
    artLooking = songId;
    void coverForSong(songId)
      .catch(() => null) // no cover: the lock screen shows the song without art
      .then((cover) => {
        if (artLooking !== songId) return;
        artLooking = null;
        artFor = { songId, cover, at: Date.now() };
        const described = session.metadata;
        if (!cover || !described || typeof MediaMetadata === 'undefined') return;
        if (described.title !== init.title || described.artist !== init.artist) return;
        try {
          session.metadata = new MediaMetadata({ ...init, artwork: imagesOf(cover) });
        } catch {
          // artwork is optional and never stops playback
        }
      });
  }
  return shown;
}

type Transport = Pick<SetPlayer, 'state' | 'togglePause' | 'next' | 'previous' | 'seek'>;

/** OS controls must act on the one authoritative mix player, never a preview or a stale render. */
export function bindMediaSession(session: MediaSession, player: Transport, getMix: () => MixItem[]): () => void {
  const playable = () => !audioOwner() && getMix().length > 0;
  const handlers: [MediaSessionAction, MediaSessionActionHandler][] = [
    ['play', () => {
      if (playable() && (player.state.phase === 'idle' || player.state.phase === 'paused')) {
        void player.togglePause();
      }
    }],
    ['pause', () => {
      if (playable() && player.state.phase === 'playing') void player.togglePause();
    }],
    ['nexttrack', () => {
      if (playable() && player.state.phase !== 'idle' && getMix()[player.state.position + 1]) {
        void player.next();
      }
    }],
    ['previoustrack', () => {
      if (playable() && player.state.phase !== 'idle') void player.previous();
    }],
    ['seekto', (details) => {
      const state = player.state;
      if (!playable() || state.inSeam || (state.phase !== 'playing' && state.phase !== 'paused')) return;
      if (!getMix()[state.position] || !Number.isFinite(state.duration) || state.duration <= 0) return;
      if (details.seekTime === undefined || !Number.isFinite(details.seekTime)) return;
      // the lock screen counts heard seconds when the song plays an edit (planner.song_edits)
      const heard = heardClock(state);
      const to = seekSecond(state, Math.min(Math.max(details.seekTime, 0), Math.max(heard.length - 1, 0)));
      void player.seek(Math.min(Math.max(to, 0), Math.max(state.duration - 1, 0)));
    }],
  ];
  const supported: MediaSessionAction[] = [];
  for (const [action, handler] of handlers) {
    try {
      session.setActionHandler(action, handler);
      supported.push(action);
    } catch {
      // Media key support differs by browser.
    }
  }
  return () => {
    for (const action of supported) {
      try { session.setActionHandler(action, null); } catch { /* Unsupported on this device. */ }
    }
    session.metadata = null;
    session.playbackState = 'none';
    try { session.setPositionState?.(); } catch { /* Optional browser feature. */ }
  };
}

/** Metadata and position always describe the audible song, not a proposed seam or draft. */
export function syncMediaSession(session: MediaSession, now: NowState, song: MixItem | undefined, mixName: string, previewing = false) {
  const current = !!song && now.phase !== 'idle' && !previewing;
  const init = current && song
    ? { title: song.title || 'Untitled', artist: song.artist || 'Unknown artist', album: mixName }
    : null;
  const artwork = init && song ? artworkFor(session, song.song_id, init) : undefined;
  session.metadata = init && typeof MediaMetadata !== 'undefined'
    ? new MediaMetadata({ ...init, ...(artwork ? { artwork } : {}) })
    : null;
  session.playbackState = current && now.phase === 'playing' ? 'playing'
    : current && now.phase === 'paused' ? 'paused' : 'none';

  try {
    if (current && (now.phase === 'playing' || now.phase === 'paused')
      && Number.isFinite(now.duration) && now.duration > 0 && Number.isFinite(now.songTime)) {
      const heard = heardClock(now);
      session.setPositionState?.({
        duration: heard.length,
        position: Math.min(Math.max(heard.time, 0), heard.length),
        playbackRate: 1,
      });
    } else {
      session.setPositionState?.();
    }
  } catch {
    // Media Session position is optional and cannot prevent playback.
  }
}
