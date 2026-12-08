import { describe, expect, it } from 'vitest';
import { scriptSeam, type SeamAbilities } from '../../dsp/seamScript';
import type { TrackTiming } from '../../dsp/seams';
import { clock } from '../../lib';
import { blendWords, fadeReason, keyRelation, type SongReading } from './blendWords';

// The words are read off a schedule the real seam script made (dsp/seamScript.ts), so a change
// there that these lines would misdescribe fails here.

const yes = { ok: true } as const;
const abilities: SeamAbilities = { beatmatch: yes, eqFilters: yes, stretch: yes, stems: { ok: false, reason: 'no stems in the browser' }, echo: yes };
const song = (bpm: number, seconds: number, confidence = 0.9): TrackTiming => ({
  beats: Array.from({ length: Math.floor(seconds / (60 / bpm)) }, (_, index) => (index * 60) / bpm),
  tempo: { bpm, confidence, ambiguous: false },
  durationSeconds: seconds,
});
const reading = (name: string, bpm: number | null, key: SongReading['key'], seconds = 240): SongReading => ({ name, seconds, bpm, key });

describe('what the landing page says about a blend (cloud.try_blend)', () => {
  it('names the move, the reason the engine gave, and the tempo, key and joining point measured', () => {
    const schedule = scriptSeam({ a: song(124, 240), b: song(126, 200), move: 'auto', abilities });
    expect(schedule.kind).toBe('beatmatch');
    const said = blendWords({
      schedule,
      from: reading('one.mp3', 124.2, { name: 'A minor', camelot: '8A' }),
      to: reading('two.mp3', 125.8, { name: 'C major', camelot: '8B' }, 200),
    });
    expect(said.fellBack).toBe(false);
    expect(said.move).toBe(`Blend, ${schedule.bars} bars`);
    // the reason is the schedule's own, word for word
    expect(said.why).toContain(schedule.why!);
    expect(said.why).toMatch(/stretched to match without changing its pitch/);
    expect(said.facts).toEqual([
      { label: 'Tempo', text: '124 BPM into 126 BPM.' },
      { label: 'Key', text: 'A minor into C major: relative keys, which share their notes.' },
      { label: 'Where they join', text: `The blend begins ${clock(schedule.startSeconds)} into the first song, on a beat, and both songs play together for ${schedule.bars} bars (${Math.round(schedule.windowSeconds)} seconds). The second song comes in from its start.` },
    ]);
    // the blend never starts before a song has had 30 seconds (dsp/seams.ts LEAVE_AFTER_SECONDS)
    expect(schedule.startSeconds).toBeGreaterThanOrEqual(30);
  });

  it('leaves out a tempo or a key that was not measured, and never invents one', () => {
    const schedule = scriptSeam({ a: song(124, 240), b: song(124, 200), move: 'auto', abilities });
    const said = blendWords({ schedule, from: reading('one.mp3', null, null), to: reading('two.mp3', 124, { name: 'C major', camelot: '8B' }) });
    expect(said.facts.map((fact) => fact.label)).toEqual(['Where they join']);
  });

  it('says a tempo-free change without claiming a beat or a number of bars', () => {
    // 100 into 120 BPM is 16.7 percent apart: past what the browser stretches, so the last beat echoes out
    const schedule = scriptSeam({ a: song(100, 240), b: song(120, 200), move: 'auto', abilities });
    expect(schedule.style).toBe('echo_out');
    const said = blendWords({ schedule, from: reading('one.mp3', 100, null), to: reading('two.mp3', 120, null) });
    expect(said.move).toBe('Echo out');
    expect(said.why).toContain('16.7 percent apart');
    const join = said.facts.find((fact) => fact.label === 'Where they join')!.text;
    expect(join).toBe(`The change lands ${clock(schedule.startSeconds)} into the first song. The second song comes in from its start.`);
  });

  it('calls a fade a fade, and blames the device or the song only for what each really did', () => {
    const unmeasured = scriptSeam({ a: song(124, 240), b: song(126, 200), move: 'auto', abilities: { ...abilities, beatmatch: { ok: false, reason: 'beatmatching is not measured on this device' } } });
    expect(unmeasured.kind).toBe('fade');
    const device = blendWords({ schedule: unmeasured, from: reading('one.mp3', 124, null), to: reading('two.mp3', 126, null) });
    expect(device.fellBack).toBe(true);
    expect(device.move).toBe('Faded');
    expect(device.why).toBe('This device could not measure the two songs in time, so SelectaDJ faded from one to the other.');
    expect(device.facts.at(-1)!.text).toMatch(/^The fade begins \d+:\d\d into the first song and takes 3 seconds\./);

    const base = { implementation: 'x', kind: 'fade' as const, startSeconds: 200, windowSeconds: 3, events: [] };
    expect(fadeReason({ ...base, reason: 'no auto: its tempo confidence is low on the outgoing song' })).toMatch(/steady beat in the first song/);
    expect(fadeReason({ ...base, reason: 'no blend: its tempo is half/double-time ambiguous on the incoming song' })).toMatch(/steady beat in the second song/);
    expect(fadeReason({ ...base, reason: 'no blend: the tempos are 12.0 percent apart and that is more than the 8 percent this browser can stretch' })).toMatch(/too far apart in tempo/);
    expect(fadeReason({ ...base, reason: 'no blend: the song is too short after the 30 s settle rule for a beatmatched overlap' })).toMatch(/too short/);
    expect(fadeReason({ ...base, reason: 'seam analysis worker failed: timeout' })).toMatch(/^This device could not measure/);
    expect(fadeReason(base)).toBe('SelectaDJ could not line these two songs up, so it faded from one to the other.');
  });

  it('describes two keys only by where they sit on the wheel', () => {
    expect(keyRelation('8A', '8A')).toBe('the same key');
    expect(keyRelation('8A', '8B')).toBe('relative keys, which share their notes');
    expect(keyRelation('8A', '9A')).toBe('neighbours on the key wheel');
    expect(keyRelation('12B', '1B')).toBe('neighbours on the key wheel');
    expect(keyRelation('8A', '2A')).toBe('not neighbours on the key wheel');
    expect(keyRelation('8A', '9B')).toBe('not neighbours on the key wheel');
    expect(keyRelation('', '8A')).toBeNull();
  });

  it('writes seconds as a clock', () => {
    expect(clock(0)).toBe('0:00');
    expect(clock(192.4)).toBe('3:12');
    expect(clock(59.6)).toBe('1:00');
  });
});
