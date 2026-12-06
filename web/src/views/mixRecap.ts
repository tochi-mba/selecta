import type { MixItem } from '../api';
import { camelotCompatible } from '../cloud/deviceMusicDiscoveries';
import type { HeardBlend } from './firstListen';

/** What a set or a room came to, for the recap card (views/MixRecapCard.tsx, flag
 * `listen.mix_recap`). Every figure is counted from blends the player reported as heard to their
 * end (audio/handoffHeard.ts, kept by views/firstListen.ts) and the measurements already on each
 * song of the mix (`bpm`, `key`), or handed in from the room (`guestLoves`). Nothing is estimated:
 * a figure with nothing measured behind it is null, and the card leaves its line out. */
export type MixRecap = {
  /** Different blends heard to their end. */
  blends: number;
  /** Different songs those blends joined. */
  songs: number;
  /** The highest measured tempo among those songs, and the song it belongs to. */
  peak: { bpm: number; title: string } | null;
  /** Blends whose two songs both have a measured key. */
  keyed: number;
  /** Of those, the blends whose two keys sit together on the Camelot wheel. */
  harmonic: number;
  /** Loves the room's guests gave, when the room said; null for a set or a room that did not say. */
  guestLoves: number | null;
  /** The measured tempos of the songs heard, in the order they played, for the drawing. */
  tempos: number[];
};

const pairKey = (blend: HeardBlend) => (blend.fromSongId !== undefined && blend.intoSongId !== undefined
  ? `s${blend.fromSongId}>s${blend.intoSongId}`
  : `i${blend.fromIndex}>i${blend.intoIndex}`);

/** The song of the mix a heard blend names: by id where the player said one, else by place. */
function songAt(mix: readonly MixItem[], id: number | undefined, index: number): MixItem | null {
  if (id === undefined) return mix[index] ?? null;
  return mix[index]?.song_id === id ? mix[index] : mix.find((item) => item.song_id === id) ?? null;
}

const measuredBpm = (song: MixItem | null) => (song && typeof song.bpm === 'number' && Number.isFinite(song.bpm) && song.bpm > 0 ? song.bpm : null);
const measuredKey = (song: MixItem | null) => (song && typeof song.key === 'string' && /^(?:[1-9]|1[0-2])[AB]$/.test(song.key) ? song.key : null);

/** The recap, or null when nothing was heard to its end. Pure. */
export function mixRecapOf(mix: readonly MixItem[], heard: readonly HeardBlend[], room: { guestLoves?: number | null } = {}): MixRecap | null {
  const unique = new Map<string, HeardBlend>();
  for (const blend of heard) unique.set(pairKey(blend), blend);
  if (!unique.size) return null;
  const songs = new Map<string, MixItem | null>();
  let keyed = 0;
  let harmonic = 0;
  for (const blend of unique.values()) {
    const from = songAt(mix, blend.fromSongId, blend.fromIndex);
    const into = songAt(mix, blend.intoSongId, blend.intoIndex);
    songs.set(blend.fromSongId !== undefined ? `s${blend.fromSongId}` : `i${blend.fromIndex}`, from);
    songs.set(blend.intoSongId !== undefined ? `s${blend.intoSongId}` : `i${blend.intoIndex}`, into);
    const a = measuredKey(from);
    const b = measuredKey(into);
    if (a && b) {
      keyed += 1;
      if (camelotCompatible(a, b)) harmonic += 1;
    }
  }
  let peak: MixRecap['peak'] = null;
  for (const song of songs.values()) {
    const bpm = measuredBpm(song);
    if (song && bpm !== null && (!peak || bpm > peak.bpm)) peak = { bpm, title: song.title };
  }
  const tempos = [...songs.values()]
    .filter((song): song is MixItem => song !== null && measuredBpm(song) !== null)
    .sort((one, other) => one.position - other.position)
    .map((song) => song.bpm as number);
  const loves = room.guestLoves;
  return {
    blends: unique.size,
    songs: songs.size,
    peak,
    keyed,
    harmonic,
    guestLoves: typeof loves === 'number' && Number.isInteger(loves) && loves >= 0 ? loves : null,
    tempos,
  };
}

/** Where each room's blends sit in this visit's heard list (views/firstListen.ts blendsThisVisit),
 * marked when this visit first sees the room open and when it sees it close (cloud/CloudShell.tsx,
 * from the shell's room session), so the room's recap counts only what was heard while it was
 * open (T-20261130-60e7). A room this visit never saw open has nothing counted. */
const roomSpans = new Map<string, { from: number; to?: number }>();
let lastClosed: string | null = null;

/** The room is open: its blends begin at `heardSoFar`, unless this visit already marked them. */
export function noteRoomOpen(roomId: string, heardSoFar: number): void {
  const span = roomSpans.get(roomId);
  if (!span) roomSpans.set(roomId, { from: heardSoFar });
  else delete span.to;
}

/** The room has closed, or this visit stopped watching it: its blends end at `heardSoFar`. */
export function noteRoomClosed(roomId: string, heardSoFar: number): void {
  const span = roomSpans.get(roomId);
  if (!span) return;
  span.to = heardSoFar;
  lastClosed = roomId;
}

/** The room this visit last saw close, for its recap on the Rooms page. */
export const lastRoomClosed = (): string | null => lastClosed;

/** The blends heard while this room was open, from the visit's heard list. */
export function blendsInRoom(roomId: string, heard: readonly HeardBlend[]): readonly HeardBlend[] {
  const span = roomSpans.get(roomId);
  return span ? heard.slice(span.from, span.to) : [];
}

/** For tests: forget every room's marks. */
export function forgetRoomSpans(): void {
  roomSpans.clear();
  lastClosed = null;
}
