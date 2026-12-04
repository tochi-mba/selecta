/** Song edits on this device (planner.song_edits): a song played as spans of itself.
 *
 * Between the seam that brought a song in and the seam that takes it out, the account's planner
 * (`POST /api/planning/edits`, src/selecta/planner_core/song_edits.py) may answer an edit: the
 * song's own seconds as spans in the order they play, each join on a downbeat where the music
 * matches on both sides. Only numbers cross: the browser asks with where the song came in and
 * where it will leave, and schedules the spans from the audio it already holds
 * (engine/schedulerEdits.ts). Outside the spans the song plays as recorded: the first span
 * carries on from the song's start and the last runs to its end, so a seam is never touched.
 *
 * A join is a 10 ms equal-power crossfade centred on the downbeat: the outgoing span plays `h`
 * samples past its cut and fades out, the incoming one starts `h` samples before its landing and
 * fades in, `n = round(0.01 * rate)` samples in all and `h = floor(n / 2)`. Each join keeps the
 * heard length exactly the sum of the spans. The exports join the same way
 * (src/selecta/render/edited_native.py, workers/export_join.py `join: "edit"`), and
 * `editedChannels` here is that arithmetic on samples, which playMap.test.ts holds to the same
 * numbers as tests/test_song_edits.py.
 *
 * Heard time is the song's own time with the edit applied: what a progress bar counts. Source
 * time stays the song's own second, what the waveform, lyrics and seeking use. Pure, so the
 * maths is tested without audio. */

/** Each join's crossfade, centred on the downbeat. */
export const EDIT_RAMP_SECONDS = 0.01;
/** A join closer than this to now when the edit arrives is not played: the song carries on. */
export const EDIT_LEAD_SECONDS = 3;
/** Most spans an edit may have (the planner makes at most three joins). */
export const MOST_SPANS = 8;

/** Seconds of the song itself. */
export type Span = { from: number; to: number };
/** The edited stretch, spans in the order they play: the first starts where the seam in handed
 * over, the last ends where the seam out begins. */
export type PlayMap = { spans: readonly Span[] };
/** A span of the whole song as it plays, from its start to its end, and the heard second it
 * starts at (heard second 0 is the song's second 0). */
export type HeardSpan = Span & { at: number };

/** Samples in one join at this rate: 441 at 44.1 kHz, 480 at 48 kHz. */
export const rampSamples = (rate: number): number => Math.round(EDIT_RAMP_SECONDS * rate);

/** The outgoing and incoming gains of one join, sampled at each sample's middle. */
export function equalPower(count: number): { out: Float32Array; in: Float32Array } {
  const out = new Float32Array(count);
  const into = new Float32Array(count);
  for (let index = 0; index < count; index += 1) {
    const t = (index + 0.5) / count;
    out[index] = Math.cos((Math.PI / 2) * t);
    into[index] = Math.sin((Math.PI / 2) * t);
  }
  return { out, in: into };
}

/** The route's answer as a map, or null when it is not one this song can play: spans in order
 * inside the song, the first from `entered`, the last to `leave`, none shorter than a bar. */
export function playMapFrom(answer: unknown, entered: number, leave: number, duration: number): PlayMap | null {
  const edit = (answer as { edit?: { spans?: unknown } } | null)?.edit;
  const raw = edit?.spans;
  if (!Array.isArray(raw) || raw.length < 2 || raw.length > MOST_SPANS) return null;
  const spans: Span[] = [];
  for (const pair of raw) {
    if (!Array.isArray(pair) || pair.length !== 2) return null;
    const [from, to] = pair;
    if (typeof from !== 'number' || typeof to !== 'number' || !Number.isFinite(from) || !Number.isFinite(to)) return null;
    if (from < 0 || to > duration + 1e-3 || to - from < 0.25) return null;
    spans.push({ from, to });
  }
  if (Math.abs(spans[0].from - entered) > 0.01 || Math.abs(spans[spans.length - 1].to - leave) > 0.01) return null;
  return { spans };
}

/** The whole song as it plays with this edit: the first span from the song's start, the last to
 * its end, each with the heard second it starts at. One span, the song itself, with no edit. */
export function heardSpans(map: PlayMap | null | undefined, duration: number): HeardSpan[] {
  if (!map || map.spans.length < 2) return [{ from: 0, to: duration, at: 0 }];
  const spans = map.spans.map((span, index) => ({
    from: index === 0 ? 0 : span.from,
    to: index === map.spans.length - 1 ? duration : span.to,
  }));
  let at = 0;
  return spans.map((span) => {
    const made = { ...span, at };
    at += span.to - span.from;
    return made;
  });
}

/** How long the song plays for with these spans. */
export function heardLengthOf(spans: readonly HeardSpan[]): number {
  const last = spans[spans.length - 1];
  return last.at + (last.to - last.from);
}

/** The heard second a song second plays at. `which`: in a loop a second plays more than once,
 * `first` its first time and `last` its last; a second the edit skips plays as the next span's
 * start. */
export function heardOf(spans: readonly HeardSpan[], second: number, which: 'first' | 'last' = 'last'): number {
  const order = which === 'first' ? spans : [...spans].reverse();
  for (const span of order) {
    if (second >= span.from && (second < span.to || span === spans[spans.length - 1])) return span.at + (second - span.from);
  }
  for (const span of spans) if (span.from > second) return span.at;
  const last = spans[spans.length - 1];
  return last.at + (second - last.from);
}

/** The song second heard at a heard second. */
export function sourceOf(spans: readonly HeardSpan[], heard: number): number {
  for (let index = spans.length - 1; index >= 0; index -= 1) {
    const span = spans[index];
    if (heard >= span.at || index === 0) return span.from + Math.max(0, heard - span.at);
  }
  return heard;
}

/** Where a seek to `second` plays from: a second the edit skips moves on to the next span. */
export function snapForward(map: PlayMap | null | undefined, duration: number, second: number): number {
  const spans = heardSpans(map, duration);
  if (spans.some((span) => second >= span.from && second < span.to)) return second;
  const next = spans.find((span) => span.from > second);
  return next ? next.from : second;
}

/** The heard second of each join (where span k ends and span k + 1 starts). */
export function joinsAt(spans: readonly HeardSpan[]): number[] {
  return spans.slice(1).map((span) => span.at);
}

/** The edit without its joins heard before `heardFrom` (a heard second): a late join is not played, and the
 * song carries on from where it was (a skip simply plays what it would have skipped; after a loop
 * that is not taken, the rest of the edit is dropped). Null when no join is left. */
export function withoutLateJoins(map: PlayMap, heardFrom: number): PlayMap | null {
  const spans = [...map.spans.map((span) => ({ ...span }))];
  // heard seconds count from the song's start, and the first span plays straight from there
  let at = spans[0].from;
  const kept: Span[] = [];
  for (let index = 0; index < spans.length; index += 1) {
    const span = spans[index];
    if (kept.length === 0) {
      kept.push(span);
    } else {
      const join = at;
      const previous = kept[kept.length - 1];
      if (join < heardFrom) {
        if (span.to <= previous.to) {
          // a loop not taken: the song plays straight from here to where the edit ends
          previous.to = spans[spans.length - 1].to;
          break;
        }
        previous.to = span.to;
      } else {
        kept.push(span);
      }
    }
    at += span.to - span.from;
  }
  return kept.length >= 2 ? { spans: kept } : null;
}

/** The song from `start` to `end` (its own seconds) through the edit, on samples, as the exports
 * join it: `start` before the first span's end and `end` after the last span's start. */
export function editedChannels(channels: readonly Float32Array[], rate: number, map: PlayMap, start: number, end: number): Float32Array[] {
  const spans = map.spans.map((span, index) => ({
    from: index === 0 ? start : span.from,
    to: index === map.spans.length - 1 ? end : span.to,
  }));
  const n = rampSamples(rate);
  const half = Math.floor(n / 2);
  const { out: down, in: up } = equalPower(n);
  const at = (seconds: number) => Math.round(seconds * rate);
  const length = spans.reduce((sum, span) => sum + (at(span.to) - at(span.from)), 0);
  return channels.map((channel) => {
    const made = new Float32Array(Math.max(0, length));
    let write = 0;
    spans.forEach((span, index) => {
      const first = at(span.from) - (index > 0 ? half : 0);
      const last = at(span.to) + (index < spans.length - 1 ? n - half : 0);
      const fadeIn = index > 0 ? n : 0;
      const fadeOut = index < spans.length - 1 ? n : 0;
      const count = last - first;
      for (let k = 0; k < count; k += 1) {
        const value = channel[first + k] ?? 0;
        let gain = 1;
        if (k < fadeIn) gain = up[k];
        if (k >= count - fadeOut) gain = down[k - (count - fadeOut)];
        if (k < fadeIn && index > 0) made[write - n + k] += Math.fround(value * gain);
        else made[write + k - fadeIn] = Math.fround(value * gain);
      }
      write += count - fadeIn;
    });
    return made;
  });
}

/** What a progress bar or a lock screen shows for the playing song: the heard second and the heard
 * length when the song plays an edit (NowState.heard), its own second and length when it does not. */
export function heardClock(now: { songTime: number; duration: number; heard?: { songTime: number; length: number } | null }): { time: number; length: number } {
  const heard = now.heard;
  if (heard && Number.isFinite(heard.songTime) && Number.isFinite(heard.length) && heard.length > 0) return { time: heard.songTime, length: heard.length };
  return { time: now.songTime, length: now.duration };
}

/** The song second a seek to `heard` (a heard second, from a lock screen) plays from. */
export function seekSecond(now: { heard?: { spans: readonly HeardSpan[] } | null }, heard: number): number {
  return now.heard?.spans.length ? sourceOf(now.heard.spans, heard) : heard;
}
