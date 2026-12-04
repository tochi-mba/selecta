/** The script's own effects as engine.ts plays them, the twins of `_key_moved`, `_played_a` and
 * `_with_swell` in src/selecta/render/engine.py: a part moved to another key (KeyMove), A braked or
 * spun backwards, and B's reverse swell. Kept apart from engine.ts so the engine only hooks them in.
 */

import { BRAKE_FLOOR, BRAKE_POWER, backspin, reverseSwell, vinylBrake } from './effects';
import type { Channels } from './filters';
import { f32, roundHalfEven } from './npy';
import type { PitchShifter } from './pitchShift';
import { heardWarp, linearGain, type MetaValue, type Part, SAMPLE_RATE, type TransitionScript } from './script';

/** `_KEY_TAIL`: seconds of moved audio made past the step back, so the shifter's last frames are
 * never heard. */
const KEY_TAIL = 0.5;

/** Whether any part of the script is moved to another key. */
export function hasKeyMove(script: TransitionScript): boolean {
  return [script.a, script.b, ...script.extras].some((part) => Boolean(part.keyMove));
}

/** `_key_moved`: the part moved `semitones` until `back`, then exactly as `placed`. The moved audio
 * is `placed` itself shifted in pitch (Python makes it in the same Rubber Band pass as the warp),
 * so both follow one warp beat for beat; an equal-power crossfade ending on `back` returns to
 * `placed`, which from `back` on is the part unmoved, sample for sample. */
export function keyMoved(part: Part, placed: Channels, count: number, pitch: PitchShifter): Channels {
  const move = part.keyMove;
  if (!move) return placed;
  const warp = heardWarp(part);
  const first = warp.output[0];
  const until = Math.min(warp.output[warp.output.length - 1], move.back + KEY_TAIL);
  if (until <= first) return placed;
  const start = roundHalfEven(first * SAMPLE_RATE);
  const length = Math.max(0, Math.min(roundHalfEven((until - first) * SAMPLE_RATE), count - start));
  const moved = pitch.shift(placed.map((channel) => channel.slice(start, start + length)), move.semitones);
  const fade = Math.max(move.fade, 1 / SAMPLE_RATE);
  const toMoved = new Float32Array(count);
  const toPlaced = new Float32Array(count);
  for (let index = 0; index < count; index += 1) {
    const across = Math.min(Math.max((index / SAMPLE_RATE - (move.back - fade)) / fade, 0), 1);
    // exactly 0 and 1 from `back` on, so the rest of the clip is the unmoved part
    toMoved[index] = across >= 1 ? 0 : Math.cos((across * Math.PI) / 2);
    toPlaced[index] = across >= 1 ? 1 : Math.sin((across * Math.PI) / 2);
  }
  return placed.map((channel, c) => {
    const out = new Float32Array(count);
    const shifted = moved[c];
    for (let index = 0; index < count; index += 1) {
      const inside = index >= start && index - start < length ? shifted[index - start] : 0;
      out[index] = f32(f32(inside * toMoved[index]) + f32(channel[index] * toPlaced[index]));
    }
    return out;
  });
}

type Settings = { [key: string]: MetaValue };

/** `_fx`: the settings of effect `name` in `meta.fx`, or null. */
function fx(script: TransitionScript, name: string): Settings | null {
  const all = script.meta.fx;
  if (!all || typeof all !== 'object' || Array.isArray(all)) return null;
  const settings = (all as Settings)[name];
  return settings && typeof settings === 'object' && !Array.isArray(settings) ? (settings as Settings) : null;
}

/** `_brake`: `fx.vinyl_brake`, or the `[start, end]` pair older scripts kept in `meta.vinyl_brake`. */
function brake(script: TransitionScript): [number, number] | null {
  const settings = fx(script, 'vinyl_brake');
  if (settings) return [Number(settings.start), Number(settings.end)];
  const old = script.meta.vinyl_brake;
  return Array.isArray(old) && old.length === 2 ? [Number(old[0]), Number(old[1])] : null;
}

/** `_brake_curve`: the brake's own power and floor in `fx.vinyl_brake`, else a motor switched off. */
function brakeCurve(script: TransitionScript): [number, number] {
  const settings = fx(script, 'vinyl_brake');
  return [Number(settings?.power ?? BRAKE_POWER), Number(settings?.floor ?? BRAKE_FLOOR)];
}

/** `_played_a`: A as the turntable plays it out, braked or spun backwards. */
export function playedA(script: TransitionScript, placed: Channels): Channels {
  const window = brake(script);
  let audio = placed;
  if (window) {
    const [power, floor] = brakeCurve(script);
    audio = vinylBrake(placed, window[0], window[1], power, floor);
  }
  const spin = fx(script, 'backspin');
  if (spin) audio = backspin(audio, Number(spin.start), Number(spin.end), Number(spin.back), Number(spin.drag ?? 0));
  return audio;
}

/** `_with_swell`: B's tails with its reverse swell added, made from B at its own level. */
export function withSwell(script: TransitionScript, placedB: Channels, tailsB: Channels): Channels {
  const swell = fx(script, 'reverse_reverb');
  if (!swell) return tailsB;
  const scale = linearGain(script.b.facts.gainDb);
  const signal = placedB.map((channel) => Float32Array.from(channel, (value) => f32(value * scale)));
  const made = reverseSwell(
    signal,
    Number(swell.at),
    Number(swell.beat),
    Number(swell.decay_seconds),
    Number(swell.damping),
    Number(swell.wet),
    Number(swell.return_highpass_hz),
  );
  return tailsB.map((channel, c) => Float32Array.from(channel, (value, index) => f32(value + made[c][index])));
}
