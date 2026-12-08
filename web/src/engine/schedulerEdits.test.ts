import { afterEach, describe, expect, it, vi } from 'vitest';
import type { SeamSchedule } from '../dsp/seams';
import { EDIT_LEAD_SECONDS } from './playMap';
import { askEdit, editMemory, EDITS_WITHIN_MS, leaveOf, playEdits, seekMs, settledAt, stopSong, type Edited, type EditsProvider } from './schedulerEdits';
import { bufferOfSeconds, FakeAudioContext, FakeBufferSourceNode, FakeGainNode } from '../test/audio';

// Song edits in the playback core (planner.song_edits): what the scheduler asks for, and the
// sources, faders and stops an edit plays as on the song's layer.

afterEach(() => vi.useRealTimers());

const schedule = (over: Partial<SeamSchedule>): SeamSchedule => ({ implementation: 'test', kind: 'beatmatch', startSeconds: 0, windowSeconds: 0, events: [], ...over });

/** A song playing on a fake context: its source wired into its fader, as the scheduler wires it. */
function playing(context: FakeAudioContext, over: { offset?: number; startedAt?: number; duration?: number } = {}) {
  const source = context.createBufferSource() as unknown as FakeBufferSourceNode;
  source.buffer = bufferOfSeconds(over.duration ?? 200) as never;
  const gain = context.createGain() as unknown as FakeGainNode;
  source.connect(gain);
  source.start(over.startedAt ?? 0, over.offset ?? 0);
  let tornDown = 0;
  source.onended = () => { tornDown += 1; };
  return {
    layer: { index: 0, songId: 7, source: source as unknown as AudioBufferSourceNode, gain: gain as unknown as GainNode, startedAt: over.startedAt ?? 0, offset: over.offset ?? 0, duration: over.duration ?? 200 },
    source,
    gain,
    tornDown: () => tornDown,
  };
}

describe('what the scheduler asks', () => {
  it('leaves at the earliest second any form of the transition out can start', () => {
    expect(leaveOf(null, 200)).toBe(197);
    expect(leaveOf(schedule({ events: [{ deck: 'b', kind: 'start', at: 150, sourceAt: 0 }] as never }), 200)).toBe(150);
    const rendered = { aStartSample: 140 * 44100, sampleRate: 44100 } as never;
    expect(leaveOf(schedule({ rendered, instead: schedule({ events: [{ deck: 'b', kind: 'start', at: 145, sourceAt: 0 }] as never }) }), 200)).toBe(140);
  });

  it('is settled once the transition in has stopped touching the song', () => {
    expect(settledAt({ at: 10, startedAt: 12 }, 0, null)).toBe(13);
    expect(settledAt({ at: 10, startedAt: 12, entering: { until: 20 } }, 0, null)).toBe(20);
    expect(settledAt({ at: 10, startedAt: 12 }, 5, schedule({ events: [{ deck: 'a', kind: 'gain', at: 30, value: 0 }] as never }))).toBe(35);
  });

  it('remembers how long the songs before played, never a song’s own', () => {
    const memory = editMemory();
    memory.note({ index: 0, songId: 1 }, 70);
    memory.note({ index: 1, songId: 2 }, 120);
    memory.note({ index: 1, songId: 2 }, 110);
    expect(memory.recent({ index: 2, songId: 3 })).toEqual([70, 110]);
    expect(memory.recent({ index: 0, songId: 1 })).toEqual([110]);
  });

  it('asks with where the song came in and where it will leave, and notes what it played', async () => {
    const context = new FakeAudioContext();
    const { layer } = playing(context, { offset: 12 });
    const asked: unknown[] = [];
    const provider: EditsProvider = async (ask) => {
      asked.push(ask);
      return { spans: [{ from: 12, to: 60 }, { from: 90, to: 150 }] };
    };
    const memory = editMemory();
    const answer = await askEdit(provider, { ...layer, settles: 0 }, schedule({ events: [{ deck: 'b', kind: 'start', at: 150, sourceAt: 0 }] as never }), memory);
    expect(asked).toEqual([{ index: 0, songId: 7, entered: 12, leave: 150, duration: 200, recent: [] }]);
    expect(answer).toEqual({ map: { spans: [{ from: 12, to: 60 }, { from: 90, to: 150 }] }, leave: 150 });
    expect(memory.recent({ index: 1, songId: 8 })).toEqual([108]);
  });

  it('does not ask about a stretch under thirty seconds, and keeps no answer that does not fit', async () => {
    const context = new FakeAudioContext();
    const { layer } = playing(context);
    const provider = vi.fn<EditsProvider>(async () => ({ spans: [{ from: 5, to: 60 }, { from: 90, to: 150 }] }));
    expect(await askEdit(provider, layer, schedule({ events: [{ deck: 'b', kind: 'start', at: 20, sourceAt: 0 }] as never }), editMemory())).toEqual({ map: null, leave: 20 });
    expect(provider).not.toHaveBeenCalled();
    // it starts at 5 s, not where the song came in
    expect(await askEdit(provider, layer, schedule({ events: [{ deck: 'b', kind: 'start', at: 150, sourceAt: 0 }] as never }), editMemory())).toEqual({ map: null, leave: 150 });
  });

  it('does not wait for a slow answer', async () => {
    vi.useFakeTimers();
    const context = new FakeAudioContext();
    const { layer } = playing(context);
    const never: EditsProvider = () => new Promise(() => undefined);
    const answer = askEdit(never, layer, null, editMemory());
    await vi.advanceTimersByTimeAsync(EDITS_WITHIN_MS + 1);
    expect(await answer).toEqual({ map: null, leave: 197 });
  });

  it('refuses a transition that would start inside an edit already playing', async () => {
    const edits = { leave: 150 } as Edited;
    const context = new FakeAudioContext();
    const { layer } = playing(context);
    const provider = vi.fn<EditsProvider>();
    expect(await askEdit(provider, { ...layer, edits }, schedule({ events: [{ deck: 'b', kind: 'start', at: 140, sourceAt: 0 }] as never }), editMemory())).toHaveProperty('refused');
    expect(await askEdit(provider, { ...layer, edits }, schedule({ events: [{ deck: 'b', kind: 'start', at: 150, sourceAt: 0 }] as never }), editMemory())).toEqual({ map: null, leave: 150 });
    expect(provider).not.toHaveBeenCalled();
  });
});

describe('an edit on the song’s layer', () => {
  const map = { spans: [{ from: 0, to: 60 }, { from: 90, to: 120 }, { from: 100, to: 150 }] };

  it('plays each later span from its own source, joined on the song’s own clock', () => {
    const context = new FakeAudioContext();
    const { layer, source, gain, tornDown } = playing(context, { startedAt: 5 });
    const made = playEdits(context as unknown as BaseAudioContext, layer, map, 150, 5)!;
    expect(made).not.toBeNull();
    // the playing source now goes through its own fader, and that fader into the song's
    expect(source.connections).toEqual([made.lead]);
    expect((made.lead as unknown as FakeGainNode).connections).toEqual([gain]);
    const half = Math.floor(441 / 2) / 44100;
    const ramp = 441 / 44100;
    // the skip at heard 60 s, the loop at heard 90 s, each on context time 5 s later
    expect(made.voices.map((voice) => (voice.source as unknown as FakeBufferSourceNode).started[0])).toEqual([
      { when: 5 + 60 - half, offset: 90 - half, duration: undefined },
      { when: 5 + 90 - half, offset: 100 - half, duration: undefined },
    ]);
    expect(made.firstUntil).toBeCloseTo(5 + 60 - half + ramp, 9);
    expect(source.stopped).toEqual([made.firstUntil]);
    expect(made.voices[0].until).toBeCloseTo(5 + 90 - half + ramp, 9);
    expect(made.voices.every((voice) => (voice.gain as unknown as FakeGainNode).connections[0] === gain)).toBe(true);
    expect(made.spans.map((span) => span.at)).toEqual([0, 60, 90]);
    // the layer is torn down when the last span ends, not the first
    source.end();
    expect(tornDown()).toBe(0);
    (made.voices[1].source as unknown as FakeBufferSourceNode).end();
    expect(tornDown()).toBe(1);
  });

  it('drops joins too close to play and leaves a song already past the edit as it is', () => {
    const context = new FakeAudioContext();
    const late = playing(context, { startedAt: 0 });
    // now is 58 s: the skip at 60 s is less than EDIT_LEAD_SECONDS away, so only the loop plays
    expect(60 - 58).toBeLessThan(EDIT_LEAD_SECONDS);
    const made = playEdits(context as unknown as BaseAudioContext, late.layer, map, 150, 58)!;
    expect(made.map.spans).toEqual([{ from: 0, to: 120 }, { from: 100, to: 150 }]);
    expect(made.voices).toHaveLength(1);
    const past = playing(context, { startedAt: 0 });
    expect(playEdits(context as unknown as BaseAudioContext, past.layer, map, 150, 149)).toBeNull();
    expect(past.source.connections).toEqual([past.gain]);
  });

  it('stops each span at the stop asked for or its own join, whichever comes first', () => {
    const context = new FakeAudioContext();
    const { layer, source } = playing(context);
    const edits = playEdits(context as unknown as BaseAudioContext, layer, map, 150, 0)!;
    stopSong({ source: layer.source, edits }, 200);
    expect(source.stopped).toEqual([edits.firstUntil, edits.firstUntil]);
    expect((edits.voices[0].source as unknown as FakeBufferSourceNode).stopped.at(-1)).toBe(edits.voices[0].until);
    expect((edits.voices[1].source as unknown as FakeBufferSourceNode).stopped.at(-1)).toBe(200);
    stopSong({ source: layer.source, edits }, 30);
    expect(source.stopped.at(-1)).toBe(30);
  });

  it('moves a seek into a skipped stretch on to the next span', () => {
    const edits = { map } as unknown as Edited;
    expect(seekMs({ duration: 200, edits }, 75_000)).toBe(90_000);
    expect(seekMs({ duration: 200, edits }, 30_000)).toBe(30_000);
    expect(seekMs({ duration: 200 }, 75_000)).toBe(75_000);
  });
});
