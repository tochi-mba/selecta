import { encodeWav } from '../engine/wav';
import { STRETCH_MAX_TEMPO_RATIO, STRETCH_MIN_TEMPO_RATIO } from '../dsp/stretchLimits';
import { flagListed } from '../flags';
import type { MediaResolver } from '../media';
import type { ChordAudition } from './deviceMusicDiscoveries';

/** Hearing one of the account's chord matches in the browser (cloud.harmonic_matches), the way
 * SelectaDJ on a computer plays it (src/selecta/discovery/hearing.py), from the numbers the
 * account sends (`POST /api/harmonic-matches/{id}/hear`) and the songs themselves, from this
 * device or the cloud library:
 *
 * 1. the chords SelectaDJ read, played plainly on a soft keyboard tone, on the first song's bars;
 * 2. the first song's matching bars with those chords underneath;
 * 3. the second song's matching bars, as recorded, with the same chords underneath in its own key
 *    (the computer moves the song to the first one's key instead; a browser keeps the recording
 *    as it is and moves the guide, which tests the same thing: do the chords sit inside it);
 * 4. both at once, when their stretches are within the browser stretch's 8 percent
 *    (dsp/stretch.ts), the second fitted to the first's length; in another key, the second is
 *    then moved to the first one's key by the browser's pitch shifter (dsp/render/pitchShift.ts,
 *    the render's own key move, every onset kept where it was), as the computer moves it
 *    (`cloud.harmonic_both_keys`). Where the shifter can't load here, the step is left out.
 *
 * Each step is made once into a short WAV and played by the page's one audio element. */

export const AUDITION_RATE = 32_000;
const NOTES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
const MAJOR = [0, 4, 7];
const MINOR = [0, 3, 7];
const GUIDE_UNDER_SONG = 0.28;
const GUIDE_ALONE = 0.8;

export type ChordStep = { key: 'chords' | 'a' | 'b' | 'both'; label: string };

/** The steps a chord match has, in order. "Both at once" only where the browser can make it, so
 * it is listed once the match's numbers have arrived (`plan`) and say it can. */
export function chordSteps(plan: ChordAudition | null, titles: { a: string; b: string }): ChordStep[] {
  const steps: ChordStep[] = [
    { key: 'chords', label: 'The chords SelectaDJ heard' },
    { key: 'a', label: `${titles.a}, with those chords` },
    { key: 'b', label: `${titles.b}, with those chords in its own key` },
  ];
  if (plan && bothTempo(plan) !== null) steps.push({ key: 'both', label: 'Both at once' });
  return steps;
}

/** Whether both at once is made for a match in two keys, the second moved to the first's key. */
export const bothKeysOn = (): boolean => flagListed('cloud.harmonic_both_keys');

/** How much the second stretch is sped up to fit the first, when both at once can be made. */
export function bothTempo(plan: ChordAudition): number | null {
  if ((plan.semitones !== 0 && !bothKeysOn()) || !(plan.seconds > 0)) return null;
  const tempo = plan.b_seconds / plan.seconds;
  return tempo >= STRETCH_MIN_TEMPO_RATIO && tempo <= STRETCH_MAX_TEMPO_RATIO ? tempo : null;
}

/** A chord name as the account writes it (`C`, `F#m`), as a root and whether it's minor. */
export function parseChord(name: string): { root: number; minor: boolean } | null {
  const minor = name.endsWith('m');
  const root = NOTES.indexOf(minor ? name.slice(0, -1) : name);
  return root < 0 ? null : { root, minor };
}

/** `hearing.chord_track`: each chord on its bar, its three notes around middle C and its root
 * two octaves down, each a soft keyboard note. Mono. */
export function chordTrack(chords: readonly string[], barStarts: readonly number[], seconds: number, rate = AUDITION_RATE): Float32Array {
  const track = new Float32Array(Math.max(0, Math.floor(seconds * rate)));
  chords.forEach((name, index) => {
    const chord = parseChord(name);
    const start = barStarts[index];
    if (!chord || start === undefined) return;
    const end = barStarts[index + 1] ?? seconds;
    const length = Math.max(end - start, 0.05);
    const notes = (chord.minor ? MINOR : MAJOR).map((step) => 261.63 * 2 ** (((chord.root + step) % 12) / 12));
    notes.push((130.81 * 2 ** (chord.root / 12)) / 2);
    const begin = Math.floor(start * rate);
    for (const hertz of notes) {
      const level = hertz > 130 ? 0.22 : 0.3;
      const count = Math.min(Math.floor(length * rate), track.length - begin);
      for (let at = 0; at < count; at += 1) {
        const t = at / rate;
        const wave = Math.sin(2 * Math.PI * hertz * t) + 0.3 * Math.sin(4 * Math.PI * hertz * t);
        track[begin + at] += wave * Math.min(t / 0.015, 1) * Math.exp(-t * 1.1) * level;
      }
    }
  });
  return track;
}

/** A stretch of a decoded song, at its loudness match, as stereo of exactly `seconds`. */
function stretchOf(song: AudioBuffer, from: number, seconds: number, gainDb: number): Float32Array[] {
  const gain = 10 ** (gainDb / 20);
  const first = Math.floor(from * song.sampleRate);
  const count = Math.floor(seconds * song.sampleRate);
  const channels = [0, 1].map((index) => song.getChannelData(Math.min(index, song.numberOfChannels - 1)));
  return channels.map((data) => {
    const out = new Float32Array(count);
    const part = data.subarray(first, first + count);
    for (let at = 0; at < part.length; at += 1) out[at] = part[at] * gain;
    return out;
  });
}

/** Everything in `parts` added together, scaled down only if it would clip (the computer's
 * limiter does more; a short audition needs no more than this). */
function mix(length: number, parts: { audio: readonly Float32Array[]; level: number }[]): Float32Array[] {
  const out = [new Float32Array(length), new Float32Array(length)];
  for (const { audio, level } of parts) {
    out.forEach((channel, index) => {
      const source = audio[Math.min(index, audio.length - 1)];
      const count = Math.min(length, source.length);
      for (let at = 0; at < count; at += 1) channel[at] += source[at] * level;
    });
  }
  let peak = 0;
  for (const channel of out) for (const value of channel) peak = Math.max(peak, Math.abs(value));
  if (peak > 0.98) for (const channel of out) for (let at = 0; at < channel.length; at += 1) channel[at] *= 0.98 / peak;
  return out;
}

function wavUrl(channels: Float32Array[], rate: number): string {
  const wav = encodeWav([{ numberOfChannels: channels.length, length: channels[0].length, sampleRate: rate, getChannelData: (index) => channels[index] }]);
  return URL.createObjectURL(new Blob([wav.bytes as BlobPart], { type: 'audio/wav' }));
}

async function decoded(resolve: MediaResolver, songId: number, rate: number): Promise<AudioBuffer> {
  const track = await resolve(songId);
  if (!track) throw new Error('One of these songs can’t be played from here right now. Connect your music again, or check it is still in your cloud library.');
  return new OfflineAudioContext(2, 1, rate).decodeAudioData(await track.data());
}

/** Every step of hearing one chord match, each a WAV address to play, in `chordSteps` order.
 * Revoke them with `URL.revokeObjectURL` once the pair is done with. */
export async function makeChordAudition(
  plan: ChordAudition,
  resolve: MediaResolver,
  rate = AUDITION_RATE,
  stretch: (channels: Float32Array[], rate: number, tempo: number) => Promise<Float32Array[] | null> = stretchWithWsola,
  shift: (channels: Float32Array[], semitones: number) => Promise<Float32Array[] | null> = shiftWithSignalsmith,
): Promise<string[]> {
  const [a, b] = await Promise.all([decoded(resolve, plan.a.song, rate), decoded(resolve, plan.b.song, rate)]);
  const length = Math.floor(plan.seconds * rate);
  const guide = chordTrack(plan.chords, plan.bar_starts, plan.seconds, rate);
  const first = stretchOf(a, plan.a.from, plan.seconds, plan.a.gain_db);
  const second = stretchOf(b, plan.b.from, plan.b_seconds, plan.b.gain_db);
  const guideB = chordTrack(plan.b_chords, plan.b_bar_starts, plan.b_seconds, rate);
  const urls = [
    wavUrl(mix(length, [{ audio: [guide], level: GUIDE_ALONE }]), rate),
    wavUrl(mix(length, [{ audio: first, level: 1 }, { audio: [guide], level: GUIDE_UNDER_SONG }]), rate),
    wavUrl(mix(second[0].length, [{ audio: second, level: 1 }, { audio: [guideB], level: GUIDE_UNDER_SONG }]), rate),
  ];
  const tempo = bothTempo(plan);
  if (tempo !== null) {
    const fitted = await stretch(second, rate, tempo);
    // in the first one's key, as `hearing._in_step` moves it: `semitones` is the second's move
    const moved = fitted && plan.semitones !== 0 ? await shift(fitted, plan.semitones).catch(() => null) : fitted;
    if (moved) urls.push(wavUrl(mix(length, [{ audio: first, level: 0.7 }, { audio: moved, level: 0.7 }]), rate));
  }
  return urls;
}

/** The render's key move (Signalsmith Stretch, loaded once), or null where it can't load here. */
async function shiftWithSignalsmith(channels: Float32Array[], semitones: number): Promise<Float32Array[] | null> {
  const { loadPitchShifter } = await import('../dsp/render/pitchShift');
  const shifter = await loadPitchShifter();
  return shifter ? shifter.shift(channels, semitones) : null;
}

async function stretchWithWsola(channels: Float32Array[], rate: number, tempo: number): Promise<Float32Array[] | null> {
  const { timeStretch } = await import('../dsp/stretch');
  const done = timeStretch(channels, rate, tempo);
  return done.status === 'ready' ? done.channels : null;
}
