/** Named stem windows (the DJ craft programme's mashup and vocals out): the stretch of a song a
 * transition script names for a stem part, such as a mashup's voice
 * (src/selecta/planner_core/recipes/mashup.py), split on this device the first time a seam needs
 * it. Nothing leaves the device: the song's own decode goes in, its voice comes out.
 *
 * Only the voice is kept. In memory that is about 28 MB for 80 s of stereo at 44.1 kHz, where all
 * four stems would be 113 MB. The band a script names (`band`: drums, bass and other) is the window
 * of the song's own decode minus that voice (`bandSlice`), cut with the very arithmetic the
 * splitter was fed (`cutStereoWindow`), so it is exactly what the splitter's other three stems add
 * up to (spleeter.ts: the stems add up to the mix). On the device each voice is kept as two 16-bit
 * planes in the derived cache (cache.ts), keyed like every stem window with `-vocals` on the end.
 */

import { stereoSingingSpans, type Span } from '../stemMoves/voice';
import type { CacheScope } from '../../media/store';
import type { StemSeparator } from '../workers/stemsSpawn';
import { decodeStems, defaultStemCacheIo, encodeStems, stemCacheKey, type StemCacheIo } from './cache';
import { STEM_MODEL } from './model';
import { cutStereoWindow, type AudioLike, type StemSongRef, type StemWindow } from './windows';

/** A stretch of one song, in whole milliseconds, as a script's stem source names it. */
export type NamedWindow = { songId: number; startMs: number; endMs: number };

/** A window's voice, stereo at the splitter's rate (44.1 kHz). */
export type Voice = { startMs: number; endMs: number; sampleRate: number; channels: [Float32Array, Float32Array] };

/** The stems a device can play from a voice alone: the voice, and the band under it. */
export const NAMED_STEMS: ReadonlySet<string> = new Set(['vocals', 'band']);
/** Voices kept in memory at once: both songs of the seam in hand, and one more. */
export const VOICES_KEPT = 3;

type StemSource = { song: number | string; role: string; start?: number; duration?: number };

/** The window a stem source names, or null for the full mix or a song that is not a catalogue id. */
export function namedWindow(source: StemSource): NamedWindow | null {
  if (source.role !== 'stem' || typeof source.song !== 'number') return null;
  const start = Number(source.start);
  const seconds = Number(source.duration);
  if (!Number.isFinite(start) || !Number.isFinite(seconds) || seconds <= 0) return null;
  const startMs = Math.max(0, Math.round(start * 1000));
  return { songId: source.song, startMs, endMs: startMs + Math.round(seconds * 1000) };
}

export const windowKey = (window: NamedWindow): string => `${window.songId}:${window.startMs}-${window.endMs}`;

/** Every window these sources name, each once, in order. */
export function namedWindows(sources: readonly StemSource[]): NamedWindow[] {
  const found = new Map<string, NamedWindow>();
  for (const source of sources) {
    const window = namedWindow(source);
    if (window && !found.has(windowKey(window))) found.set(windowKey(window), window);
  }
  return [...found.values()];
}

/** The stem sources a script's JSON names (`a`, `b`, `extras`), read without parsing the script,
 * so the studio can start splitting while the seam maker is busy with another option. */
export function namedWindowsInJson(script: unknown): NamedWindow[] {
  if (!script || typeof script !== 'object') return [];
  const json = script as { a?: { source?: unknown }; b?: { source?: unknown }; extras?: { source?: unknown }[] };
  const parts = [json.a, json.b, ...(Array.isArray(json.extras) ? json.extras : [])];
  const sources: StemSource[] = [];
  for (const part of parts) {
    const source = part?.source as { song?: unknown; role?: unknown; window?: { start?: unknown; duration?: unknown } } | undefined;
    if (!source || source.role !== 'stem' || typeof source.song !== 'number') continue;
    sources.push({ song: source.song, role: 'stem', start: Number(source.window?.start), duration: Number(source.window?.duration) });
  }
  return namedWindows(sources);
}

const stemWindowOf = (window: NamedWindow): StemWindow => ({ role: 'named', startMs: window.startMs, endMs: window.endMs });

/** The voice's cache key: the stem window's own, with `-vocals` on the end. */
export function voiceCacheKey(song: Pick<StemSongRef, 'songId' | 'contentSha256'>, window: NamedWindow, scope: CacheScope, implementation = STEM_MODEL.implementation): string {
  return `${stemCacheKey(song, window, scope, implementation)}-vocals`;
}

/** Samples `from` to `to` (end exclusive) of the band under a voice: the song's window, cut and
 * resampled exactly as the splitter was fed it, minus the voice. */
export function bandSlice(audio: AudioLike, voice: Voice, from: number, to: number): [Float32Array, Float32Array] {
  const mix = cutStereoWindow(audio, { role: 'named', startMs: voice.startMs, endMs: voice.endMs }, voice.sampleRate);
  const end = Math.max(from, Math.min(to, mix[0].length, voice.channels[0].length));
  return [0, 1].map((channel) => {
    const out = mix[channel].slice(from, end);
    const sung = voice.channels[channel];
    for (let index = 0; index < out.length; index += 1) out[index] -= sung[from + index];
    return out;
  }) as [Float32Array, Float32Array];
}

/** Where the voice sings, in song seconds (vocal_sense.py `spans_in`, as stemMoves/voice.ts). */
export function voiceSpans(voice: Voice): Span[] {
  return stereoSingingSpans(voice.channels, voice.startMs / 1000, voice.sampleRate);
}

export type NamedStemsOptions = {
  separate: StemSeparator;
  /** The device gate (dsp/stems/deviceGate.ts `stemsRunHere`): no split runs while it says no. */
  canRun: () => { ok: true } | { ok: false; why: string };
  scope: CacheScope | (() => CacheScope);
  io?: StemCacheIo;
  kept?: number;
};

type Splitting = { promise: Promise<Voice | null>; controller: AbortController; waiting: number };

/** The voices of named windows, split once on this device: from memory, else the derived cache,
 * else the splitter (one window at a time, as the prefetcher does). A caller that stops waiting
 * lets go of its window; a split nobody waits for any more is cancelled. */
export class NamedStems {
  private readonly kept = new Map<string, Voice>();
  private readonly splitting = new Map<string, Splitting>();
  private readonly io: StemCacheIo;
  private queue: Promise<unknown> = Promise.resolve();

  constructor(private readonly options: NamedStemsOptions) {
    this.io = options.io ?? defaultStemCacheIo;
  }

  /** Why no window can be split here now, or null when one can. */
  cannotSplit(): string | null {
    const gate = this.options.canRun();
    return gate.ok ? null : gate.why;
  }

  private scope(): CacheScope {
    return typeof this.options.scope === 'function' ? this.options.scope() : this.options.scope;
  }

  /** The voice when it is already in memory, else null; never splits. */
  held(window: NamedWindow): Voice | null {
    return this.kept.get(windowKey(window)) ?? null;
  }

  /** The window's voice, split here when it never was; null when it cannot be had. */
  voice(song: Pick<StemSongRef, 'songId' | 'contentSha256'>, audio: AudioLike, window: NamedWindow, signal?: AbortSignal): Promise<Voice | null> {
    const key = windowKey(window);
    const held = this.kept.get(key);
    if (held) {
      this.kept.delete(key);
      this.kept.set(key, held);
      return Promise.resolve(held);
    }
    if (signal?.aborted) return Promise.resolve(null);
    let entry = this.splitting.get(key);
    if (!entry) {
      const controller = new AbortController();
      // no voice: the move goes on without it, as for a song with none
      const promise = this.find(song, audio, window, controller.signal).catch(() => null).then((voice) => {
        if (this.splitting.get(key) === entry) this.splitting.delete(key);
        if (voice) this.keep(key, voice);
        return voice;
      });
      entry = { promise, controller, waiting: 0 };
      this.splitting.set(key, entry);
    }
    const mine = entry;
    mine.waiting += 1;
    if (!signal) return mine.promise;
    return new Promise<Voice | null>((resolve) => {
      const stop = () => {
        mine.waiting -= 1;
        if (mine.waiting <= 0 && this.splitting.get(key) === mine) {
          mine.controller.abort();
          this.splitting.delete(key);
        }
        resolve(null);
      };
      signal.addEventListener('abort', stop, { once: true });
      void mine.promise.then((voice) => {
        signal.removeEventListener('abort', stop);
        if (!signal.aborted) resolve(voice);
      });
    });
  }

  /** Stop every split and forget every voice. */
  clear(): void {
    for (const entry of this.splitting.values()) entry.controller.abort();
    this.splitting.clear();
    this.kept.clear();
  }

  private keep(key: string, voice: Voice): void {
    this.kept.delete(key);
    this.kept.set(key, voice);
    while (this.kept.size > (this.options.kept ?? VOICES_KEPT)) this.kept.delete(this.kept.keys().next().value as string);
  }

  private async find(song: Pick<StemSongRef, 'songId' | 'contentSha256'>, audio: AudioLike, window: NamedWindow, signal: AbortSignal): Promise<Voice | null> {
    const key = voiceCacheKey(song, window, this.scope());
    const stored = await this.io.read(key).catch(() => null); // an unreadable kept voice is split again below
    if (stored) {
      const decoded = decodeStems(stored);
      if (decoded && decoded.sampleRate === STEM_MODEL.sampleRate && decoded.planes.length === 2) {
        return { startMs: window.startMs, endMs: window.endMs, sampleRate: decoded.sampleRate, channels: [decoded.planes[0], decoded.planes[1]] };
      }
      await this.io.evict(key).catch(() => undefined); // a kept voice that will not go is overwritten by the split below
    }
    // one split at a time: the splitter's worker holds one model
    const turn = this.queue.then(() => this.split(audio, window, signal));
    this.queue = turn.catch(() => undefined); // the queue only orders splits; this caller awaits turn and sees its failure
    const voice = await turn;
    if (voice) await this.io.write(key, encodeStems(voice.channels, voice.sampleRate)).catch(() => undefined); // a voice that cannot be kept is split again next time
    return voice;
  }

  private async split(audio: AudioLike, window: NamedWindow, signal: AbortSignal): Promise<Voice | null> {
    if (signal.aborted || this.cannotSplit()) return null;
    const channels = cutStereoWindow(audio, stemWindowOf(window), STEM_MODEL.sampleRate);
    if (!channels[0].length) return null;
    const result = await this.options.separate(channels, { signal, owned: true });
    const at = STEM_MODEL.stems.indexOf('vocals');
    const left = result.stems[at * 2];
    const right = result.stems[at * 2 + 1];
    if (!left || !right || left.length !== right.length) return null;
    // the other six planes go now: only the voice is kept
    return { startMs: window.startMs, endMs: window.endMs, sampleRate: STEM_MODEL.sampleRate, channels: [left, right] };
  }
}
