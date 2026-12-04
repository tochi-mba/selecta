/** The effects of src/selecta/render/dsp.py: the sends (the darkening echo and the noise-hall
 * wash), the turntable's own moves on A (vinyl brake, backspin) and B's reverse swell. Each follows
 * Python's arithmetic step for step, so a script that stretches nothing renders here as it does
 * there, sample for sample (the family-a goldens). */

import { convolveStereo } from './convolve';
import { type Channels, filtfilt, geomspace, lowpassSection, zeroPhaseHighpass, zeroPhaseLowpass } from './filters';
import { f32, interp, roundHalfEven } from './npy';
import { standardNormalsF32 } from './rng';
import { SAMPLE_RATE } from './script';

/** `echo_tail`: repeats only, each one through the damping lowpass again, the sum high-passed. */
export function echoTail(
  send: Channels,
  delaySeconds: number,
  feedback: number,
  wet: number,
  returnHighpassHz: number,
  dampLowpassHz: number,
  total: number,
): Channels {
  const spacing = roundHalfEven(delaySeconds * SAMPLE_RATE);
  let delay = spacing;
  const tail = send.map(() => new Float32Array(total));
  let voice = send;
  let gain = wet;
  while (gain > 0.01) {
    const tailEnd = Math.min(total, send[0].length + delay);
    const length = tailEnd - delay;
    if (length <= 0) break;
    voice = zeroPhaseLowpass(voice, dampLowpassHz);
    const scale = f32(gain);
    tail.forEach((channel, c) => {
      const source = voice[c];
      for (let index = 0; index < length; index += 1) channel[delay + index] = f32(channel[delay + index] + f32(source[index] * scale));
    });
    gain *= feedback;
    delay += spacing;
  }
  return zeroPhaseHighpass(tail, returnHighpassHz);
}

const NOISE_SEED = 11;
let noise: Float32Array = new Float32Array(0);

/** The first `count` values of `default_rng(11).standard_normal`, kept and extended as needed:
 * numpy fills a (samples, 2) array row by row, so a shorter room is a prefix of a longer one. */
function roomNoise(count: number): Float32Array {
  if (noise.length < count) noise = standardNormalsF32(NOISE_SEED, count);
  return noise;
}

/** `room_response(decay_seconds, damping, seed=11)`: decaying noise, highs dying first, each
 * channel at unit energy, with 15 ms of silence in front. */
export function roomResponse(decaySeconds = 2.2, damping = 0.45): Channels {
  const length = Math.trunc(decaySeconds * 1.5 * SAMPLE_RATE);
  const values = roomNoise(2 * length);
  const raw = [new Float32Array(length), new Float32Array(length)];
  for (let index = 0; index < length; index += 1) {
    raw[0][index] = values[2 * index];
    raw[1][index] = values[2 * index + 1];
  }
  const low = zeroPhaseLowpass(raw, 700);
  const lowScale = f32(-6.91);
  const lowDivisor = f32(decaySeconds);
  const highDivisor = f32(decaySeconds * Math.max(1 - damping, 0.1));
  const onset = Math.trunc(0.012 * SAMPLE_RATE);
  const ramp = new Float32Array(onset);
  for (let index = 0; index < onset; index += 1) ramp[index] = index === onset - 1 ? 1 : index * (1 / (onset - 1));
  const response = [new Float32Array(length), new Float32Array(length)];
  for (let index = 0; index < length; index += 1) {
    const time = f32(index / SAMPLE_RATE);
    const scaled = f32(lowScale * time);
    const lowDecay = f32(Math.exp(f32(scaled / lowDivisor)));
    const highDecay = f32(Math.exp(f32(scaled / highDivisor)));
    for (let c = 0; c < 2; c += 1) {
      const high = f32(raw[c][index] - low[c][index]);
      let value = f32(f32(low[c][index] * lowDecay) + f32(high * highDecay));
      if (index < onset) value = f32(value * ramp[index]);
      response[c][index] = value;
    }
  }
  // np.sum over axis 0 of a (samples, 2) array adds row after row, in float32
  for (let c = 0; c < 2; c += 1) {
    let energy = 0;
    for (const value of response[c]) energy = f32(energy + f32(value * value));
    const norm = f32(f32(Math.sqrt(energy)) + f32(1e-9));
    for (let index = 0; index < length; index += 1) response[c][index] = f32(response[c][index] / norm);
  }
  const predelay = Math.trunc(0.015 * SAMPLE_RATE);
  return response.map((channel) => {
    const out = new Float32Array(predelay + length);
    out.set(channel, predelay);
    return out;
  });
}

/** `reverb_tail`: the send through the room, cut to the send's length, times `wet`, high-passed. */
export function reverbTail(send: Channels, decaySeconds: number, damping: number, wet: number, returnHighpassHz: number): Channels {
  const response = roomResponse(decaySeconds, damping);
  const tail = convolveStereo(send, response, send[0].length);
  const scale = f32(wet);
  for (const channel of tail) for (let index = 0; index < channel.length; index += 1) channel[index] = f32(channel[index] * scale);
  return zeroPhaseHighpass(tail, returnHighpassHz);
}

/** `np.interp(x, np.arange(n), channel)` for one x, by numpy's arithmetic, so a read between two
 * samples rounds as Python's does. */
function readAt(channel: Float32Array, x: number): number {
  const last = channel.length - 1;
  if (x >= last) return channel[last];
  if (x <= 0) return channel[0];
  const j = Math.floor(x);
  if (j === x) return channel[j];
  return (channel[j + 1] - channel[j]) * (x - j) + channel[j];
}

/** `np.linspace(0, 1, count)[index]`: index times the step, the last exactly 1. */
function unitAt(index: number, count: number): number {
  return index === count - 1 ? 1 : index * (1 / (count - 1));
}

/** `dsp.BRAKE_POWER`, `dsp.BRAKE_FLOOR`: today's brake, a motor switched off. */
export const BRAKE_POWER = 2.0;
export const BRAKE_FLOOR = 0.08;

/** `vinyl_brake`: a turntable brake over `[startS, endS]`, speed and pitch falling together as
 * `1 - (1 - floor) u^power`, from 1x to `floor`; audio outside the window untouched. The default
 * is the motor switched off (0.08x, quadratic); a power of 1 is a hand stop, 3 a slow motor. */
export function vinylBrake(
  audio: Channels,
  startS: number,
  endS: number,
  power: number = BRAKE_POWER,
  floor: number = BRAKE_FLOOR,
): Channels {
  const total = audio[0].length;
  const lo = Math.max(0, roundHalfEven(startS * SAMPLE_RATE));
  const hi = Math.min(total, roundHalfEven(endS * SAMPLE_RATE));
  const span = hi - lo;
  if (span <= 4) return audio;
  const out = audio.map((channel) => Float32Array.from(channel));
  const standard = power === BRAKE_POWER && floor === BRAKE_FLOOR;
  const fall = (1.0 - floor) / (power + 1.0);
  for (let index = 0; index < span; index += 1) {
    const u = unitAt(index, span);
    // the integral of the speed 1 - 0.92 u^2 (or 1 - (1 - floor) u^power)
    const position = standard ? lo + span * (u - (0.92 / 3.0) * u ** 3) : lo + span * (u - fall * u ** (power + 1.0));
    audio.forEach((channel, c) => {
      out[c][lo + index] = f32(readAt(channel, position));
    });
  }
  return out;
}

export const BACKSPIN_ATTACK = 0.06;
export const BACKSPIN_FADE_FROM = 0.75;
export const BACKSPIN_LEVEL = 0.8;
export const BACKSPIN_MOST_HZ = 16000;
export const BACKSPIN_ALIAS = 0.45;

/** `_spin_path`: for each of a spin's `span` output samples, how far back it reads (samples) and
 * how fast (samples per sample): (1 - (1 - u)^3)(1 - e^(-u/attack)), ending `backSamples` back. */
export const BACKSPIN_MOST_DRAG = 0.5;

export function spinPath(span: number, backSamples: number, drag = 0): { distance: Float64Array; speed: Float64Array } {
  // `_spin_path`'s hand drag: the record plays on forwards, slowing evenly to a stop, for the
  // first floor(drag * span) samples, then is thrown from where it stopped
  const split = Math.floor(Math.min(Math.max(drag, 0), BACKSPIN_MOST_DRAG) * span);
  if (split > 0) {
    const thrown = spinPath(span - split, backSamples);
    const distance = new Float64Array(span);
    const speed = new Float64Array(span);
    for (let index = 0; index < split; index += 1) {
      const t = index / split;
      distance[index] = -(split * (t - (t * t) / 2.0));
      speed[index] = 1.0 - t;
    }
    for (let index = split; index < span; index += 1) {
      distance[index] = thrown.distance[index - split] - split / 2.0;
      speed[index] = thrown.speed[index - split];
    }
    return { distance, speed };
  }
  const shape = new Float64Array(span);
  const slope = new Float64Array(span);
  for (let index = 0; index < span; index += 1) {
    const u = unitAt(index, span);
    const rise = 1 - Math.exp(-u / BACKSPIN_ATTACK);
    const left = 1 - u;
    const turn = 1 - left ** 3;
    shape[index] = turn * rise;
    slope[index] = 3 * (left * left) * rise + (turn * Math.exp(-u / BACKSPIN_ATTACK)) / BACKSPIN_ATTACK;
  }
  const scale = backSamples / shape[span - 1];
  const perSample = scale / (span - 1);
  return { distance: shape.map((value) => value * scale), speed: slope.map((value) => value * perSample) };
}

/** `backspin`: the record thrown backwards over `[startS, endS]`, reading `backS` seconds back,
 * fast then slowing, its level falling with the square root of the speed below real speed, fading
 * over its last quarter, and silent after `endS`. Read through a bank of fixed zero-phase
 * lowpasses crossfaded by each sample's own speed, so nothing aliases. */
export function backspin(audio: Channels, startS: number, endS: number, backS: number, drag = 0): Channels {
  const total = audio[0].length;
  const lo = Math.max(0, roundHalfEven(startS * SAMPLE_RATE));
  const hi = Math.min(total, roundHalfEven(endS * SAMPLE_RATE));
  const span = hi - lo;
  const back = Math.min(backS * SAMPLE_RATE, lo - 2.0);
  if (span <= 4 || back <= 1) return audio;
  const { distance, speed } = spinPath(span, back, drag);
  let most = -Infinity;
  let least = Infinity;
  for (const value of distance) {
    if (value > most) most = value;
    if (value < least) least = value;
  }
  const first = Math.max(0, Math.floor(lo - most) - 1);
  const ahead = Math.max(0, Math.ceil(-least));
  const region = audio.map((channel) => channel.slice(first, lo + 2 + ahead));
  const cutoffs = new Float64Array(span);
  let low = Infinity;
  let high = -Infinity;
  for (let index = 0; index < span; index += 1) {
    const cutoff = Math.min(BACKSPIN_MOST_HZ, (BACKSPIN_ALIAS * SAMPLE_RATE) / Math.max(speed[index], 1));
    cutoffs[index] = cutoff;
    if (cutoff < low) low = cutoff;
    if (cutoff > high) high = cutoff;
  }
  // `_filter_bank`'s members, as sweep_filter makes them
  const count = Math.max(2, Math.ceil(Math.log2(Math.max(high / Math.max(low, 1), 1.01)) * 3) + 1);
  const centres = geomspace(Math.max(low, 10), Math.min(high, SAMPLE_RATE * 0.45), count);
  const logCentres = Float64Array.from(centres, Math.log);
  const steps = Float64Array.from({ length: count }, (_, index) => index);
  const lower = new Int32Array(span);
  const fraction = new Float32Array(span);
  const gain = new Float32Array(span);
  for (let index = 0; index < span; index += 1) {
    const where = interp(Math.log(cutoffs[index]), logCentres, steps);
    lower[index] = Math.min(Math.trunc(where), count - 2);
    fraction[index] = where - lower[index];
    const fade = Math.min(Math.max((unitAt(index, span) - BACKSPIN_FADE_FROM) / (1 - BACKSPIN_FADE_FROM), 0), 1);
    gain[index] = BACKSPIN_LEVEL * Math.sqrt(Math.min(speed[index], 1)) * Math.cos((fade * Math.PI) / 2);
  }
  const offset = lo - first;
  const out = audio.map((channel) => {
    const copy = Float32Array.from(channel);
    copy.fill(0, hi);
    return copy;
  });
  region.forEach((channel, c) => {
    const below = new Float32Array(span);
    const above = new Float32Array(span);
    const member = new Float32Array(channel.length);
    for (let m = 0; m < count; m += 1) {
      let used = false;
      for (let index = 0; index < span && !used; index += 1) used = lower[index] === m || lower[index] + 1 === m;
      if (!used) continue;
      filtfilt(lowpassSection(centres[m]), channel, member);
      for (let index = 0; index < span; index += 1) {
        if (lower[index] === m) below[index] = f32(readAt(member, offset - distance[index]));
        else if (lower[index] + 1 === m) above[index] = f32(readAt(member, offset - distance[index]));
      }
    }
    const target = out[c];
    for (let index = 0; index < span; index += 1) {
      const spun = f32(f32(below[index] * f32(1 - fraction[index])) + f32(above[index] * fraction[index]));
      target[lo + index] = f32(spun * gain[index]);
    }
  });
  return out;
}

/** `reverse_swell`: the beat landing at `atS` reversed, through the room of `reverbTail`, reversed
 * back, so its reverb rises out of nothing into `atS` and stops there with a `fadeS` fade; its
 * last half beat `wet` times the beat's own level (root mean square). The swell alone. */
export function reverseSwell(
  audio: Channels,
  atS: number,
  beatS: number,
  decaySeconds: number,
  damping: number,
  wet: number,
  returnHighpassHz: number,
  fadeS = 0.005,
): Channels {
  const total = audio[0].length;
  const out = audio.map(() => new Float32Array(total));
  const at = roundHalfEven(atS * SAMPLE_RATE);
  const size = roundHalfEven(beatS * SAMPLE_RATE);
  if (size <= 0 || at <= 0 || at >= total) return out;
  // the room's length (`room_response`)
  const room = Math.trunc(decaySeconds * 1.5 * SAMPLE_RATE) + Math.trunc(0.015 * SAMPLE_RATE);
  const hitLength = Math.min(size, total - at);
  const send = audio.map((channel) => {
    const reversed = new Float32Array(size + room);
    for (let index = 0; index < hitLength; index += 1) reversed[size - 1 - index] = channel[at + index];
    return reversed;
  });
  const tail = reverbTail(send, decaySeconds, damping, 1.0, returnHighpassHz);
  const top = Math.min(room, Math.max(1, Math.trunc(size / 2)));
  let riseEnergy = 0;
  let hitEnergy = 0;
  audio.forEach((channel, c) => {
    // the reversed tail's last `top` samples are tail[size .. size + top - 1]
    for (let index = 0; index < top; index += 1) { const value = tail[c][size + index]; riseEnergy += value * value; }
    for (let index = 0; index < hitLength; index += 1) { const value = channel[at + index]; hitEnergy += value * value; }
  });
  const riseLevel = Math.sqrt(riseEnergy / (top * audio.length));
  const hitLevel = Math.sqrt(hitEnergy / (hitLength * audio.length));
  if (!(riseLevel > 0) || !(hitLevel > 0)) return out;
  const scale = f32((wet * hitLevel) / riseLevel);
  const begin = at - room;
  const ramp = Math.min(at, roundHalfEven(fadeS * SAMPLE_RATE));
  out.forEach((target, c) => {
    const source = tail[c];
    // rise[k] = tail[size + room - 1 - k], for k from 0 to room
    for (let k = Math.max(0, -begin); k < room; k += 1) target[begin + k] = f32(source[size + room - 1 - k] * scale);
    if (ramp > 1) {
      for (let index = 0; index < ramp; index += 1) {
        const closing = f32(Math.cos((unitAt(index, ramp) * Math.PI) / 2));
        target[at - ramp + index] = f32(target[at - ramp + index] * closing);
      }
    }
  });
  return out;
}
