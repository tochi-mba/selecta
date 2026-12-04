import { describe, expect, it } from 'vitest';
import {
  editedChannels,
  equalPower,
  heardClock,
  heardLengthOf,
  heardOf,
  heardSpans,
  joinsAt,
  playMapFrom,
  rampSamples,
  seekSecond,
  snapForward,
  sourceOf,
  withoutLateJoins,
} from './playMap';

// Song edits' pure maths (planner.song_edits): the spans as heard, the two clocks, what is kept
// of a late edit, and the join on samples, held to the same numbers as tests/test_song_edits.py.

const RATE = 44100;

/** Exact in float32 in both languages (test_song_edits.py `_signal` builds the same). */
function signal(frames: number): Float32Array[] {
  return [0, 1].map((channel) => Float32Array.from({ length: frames }, (_, k) => (((k * 7919 + channel * 104729) % 2001) - 1000) / 1000));
}

describe('a join', () => {
  it('is 10 ms of equal power: 441 samples at 44.1 kHz, 480 at 48 kHz', () => {
    expect(rampSamples(44100)).toBe(441);
    expect(rampSamples(48000)).toBe(480);
    const { out, in: into } = equalPower(441);
    for (let k = 0; k < 441; k += 1) expect(out[k] ** 2 + into[k] ** 2).toBeCloseTo(1, 5);
    expect(out[0]).toBeGreaterThan(0.99);
    expect(into[440]).toBeGreaterThan(0.99);
  });

  it('on samples is the export’s, sample for sample', () => {
    const made = editedChannels(signal(3 * RATE), RATE, { spans: [{ from: 0.5, to: 1 }, { from: 2, to: 2.5 }, { from: 1.5, to: 3 }] }, 0.25, 2.75);
    expect(made[0].length).toBe(33075 + 22050 + 55125);
    const expected: Record<number, [number, number]> = {
      0: [0.3440000116825104, -0.9800000190734863],
      32854: [-0.8510000109672546, -0.17399999499320984],
      32855: [-0.9352184534072876, -0.2605774998664856],
      33074: [0.20734596252441406, -0.25518903136253357],
      33075: [0.08555993437767029, -0.37193816900253296],
      33295: [-0.944563090801239, -0.2663584351539612],
      33296: [0.972000002861023, -0.35199999809265137],
      54905: [-0.876442015171051, -0.19823744893074036],
      55125: [-0.3577960431575775, -0.8152941465377808],
      55225: [0.48795047402381897, -0.43422219157218933],
      110249: [-0.1379999965429306, 0.5389999747276306],
    };
    for (const [index, [left, right]] of Object.entries(expected)) {
      expect([made[0][Number(index)], made[1][Number(index)]]).toEqual([left, right]);
    }
    let sum = 0;
    for (const channel of made) for (const value of channel) sum += value;
    expect(sum).toBeCloseTo(5.44324847694952, 5);
  });
});

describe('the spans as heard', () => {
  // a skip from 60 s to 90 s, then a loop back from 120 s to 100 s, out at 150 s of a 200 s song
  const map = { spans: [{ from: 10, to: 60 }, { from: 90, to: 120 }, { from: 100, to: 150 }] };
  const spans = heardSpans(map, 200);

  it('run from the song’s start to its end, each starting where the last ended', () => {
    expect(spans).toEqual([{ from: 0, to: 60, at: 0 }, { from: 90, to: 120, at: 60 }, { from: 100, to: 200, at: 90 }]);
    expect(heardLengthOf(spans)).toBe(190);
    expect(joinsAt(spans)).toEqual([60, 90]);
    expect(heardSpans(null, 200)).toEqual([{ from: 0, to: 200, at: 0 }]);
  });

  it('map song seconds to heard seconds and back', () => {
    expect(heardOf(spans, 30)).toBe(30);
    expect(heardOf(spans, 95)).toBe(65);
    // a looped second plays twice: its first time and its last
    expect(heardOf(spans, 110, 'first')).toBe(80);
    expect(heardOf(spans, 110, 'last')).toBe(100);
    // a skipped second plays as the next span's start
    expect(heardOf(spans, 75)).toBe(60);
    for (const heard of [0, 30, 59.5, 60, 75, 89.9, 90, 150, 189]) expect(heardOf(spans, sourceOf(spans, heard), heard >= 90 ? 'last' : 'first')).toBeCloseTo(heard, 9);
  });

  it('snap a seek into a skipped stretch forward', () => {
    expect(snapForward(map, 200, 75)).toBe(90);
    expect(snapForward(map, 200, 30)).toBe(30);
    expect(snapForward(null, 200, 75)).toBe(75);
  });
});

describe('an answer from the account', () => {
  it('is kept only as a map this song can play', () => {
    const answer = { edit: { spans: [[10, 60], [90, 150]], heard: 110 } };
    expect(playMapFrom(answer, 10, 150, 200)).toEqual({ spans: [{ from: 10, to: 60 }, { from: 90, to: 150 }] });
    expect(playMapFrom({ edit: null }, 10, 150, 200)).toBeNull();
    expect(playMapFrom(answer, 12, 150, 200)).toBeNull();
    expect(playMapFrom(answer, 10, 140, 200)).toBeNull();
    expect(playMapFrom({ edit: { spans: [[10, 60]] } }, 10, 60, 200)).toBeNull();
    expect(playMapFrom({ edit: { spans: [[10, 60], [90, 250]] } }, 10, 250, 200)).toBeNull();
    expect(playMapFrom({ edit: { spans: [[10, 60], ['90', 150]] } }, 10, 150, 200)).toBeNull();
  });

  it('that arrives late drops the joins already passed and plays on from there', () => {
    const map = { spans: [{ from: 10, to: 60 }, { from: 90, to: 120 }, { from: 100, to: 150 }] };
    expect(withoutLateJoins(map, 50)).toEqual(map);
    // the skip at heard 60 is passed: the song plays on through what it would have skipped
    expect(withoutLateJoins(map, 65)).toEqual({ spans: [{ from: 10, to: 120 }, { from: 100, to: 150 }] });
    // a loop not taken: nothing of the edit is left
    expect(withoutLateJoins({ spans: [{ from: 10, to: 60 }, { from: 40, to: 150 }] }, 70)).toBeNull();
  });
});

describe('the clock a person sees', () => {
  it('counts heard seconds when the song plays an edit, and seeks back to the song’s own', () => {
    const spans = heardSpans({ spans: [{ from: 10, to: 60 }, { from: 90, to: 150 }] }, 200);
    expect(heardClock({ songTime: 100, duration: 200 })).toEqual({ time: 100, length: 200 });
    expect(heardClock({ songTime: 100, duration: 200, heard: { songTime: 70, length: 170 } })).toEqual({ time: 70, length: 170 });
    expect(seekSecond({ heard: { spans } }, 70)).toBe(100);
    expect(seekSecond({}, 70)).toBe(70);
  });
});
