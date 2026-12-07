import { describe, expect, it } from 'vitest';
import type { RenderedClip, SeamSchedule } from '../dsp/seams';
import { buildGraph } from './graph';
import { createScheduler, type LoadedTrack } from './scheduler';
import type { EditAsk } from './schedulerEdits';
import { createEngineStore } from './state';
import { FakeAudioBuffer, FakeAudioContext, manualTimers, settle } from '../test/audio';

// The scheduler with song edits (planner.song_edits): it asks for the playing song's edit once
// the transition out is known, plays the spans, and reads the transition's times on the edited
// clock, so the clip still lands on the very sample of A it was rendered over.

const RATE = 44_100;

function contextAt(rate: number) {
  const context = new FakeAudioContext();
  context.sampleRate = rate;
  Object.assign(context, {
    createBuffer: (channels: number, length: number, sampleRate: number) => {
      const buffer = Object.assign(new FakeAudioBuffer(channels, length, sampleRate), {
        copyToChannel(data: Float32Array, channel: number) { buffer.data[channel].set(data); },
      });
      return buffer;
    },
  });
  return context;
}

function clip(aStart: number, bEnd: number, seconds: number): RenderedClip {
  const length = Math.round(seconds * RATE) + 3;
  return {
    channels: [new Float32Array(length), new Float32Array(length)], sampleRate: RATE,
    aStartSample: Math.round(aStart * RATE), bEndSample: Math.round(bEnd * RATE), levels: { a: 1, b: 1 }, switchAt: seconds / 2,
    bWarp: { output: [0, length / RATE], source: [bEnd - length / RATE, bEnd] }, implementation: 'web-render-1+wsola-stretch-v1',
  };
}

describe('a song with an edit', () => {
  it('plays its spans and lands the rendered clip on the edited clock', async () => {
    const context = contextAt(RATE);
    const graph = buildGraph(context as unknown as BaseAudioContext);
    const timers = manualTimers();
    const buffers = [new FakeAudioBuffer(2, 120 * RATE, RATE), new FakeAudioBuffer(2, 60 * RATE, RATE)];
    const made = clip(100, 3, 12);
    const asked: EditAsk[] = [];
    const scheduler = createScheduler({
      graph, store: createEngineStore(), timers,
      load: async (index): Promise<LoadedTrack> => (buffers[index] ? { kind: 'buffer', buffer: buffers[index] as unknown as AudioBuffer } : { kind: 'missing' }),
      hold: async () => { await context.suspend(); },
      wake: async () => { await context.resume(); return true; },
      seam: (request): SeamSchedule | null => (request.fromIndex === 0 ? {
        implementation: made.implementation, kind: 'beatmatch', startSeconds: 100, windowSeconds: 12,
        events: [{ deck: 'b', kind: 'start', at: 1, sourceAt: 0 }], rendered: made, chosenBy: { by: 'account-rendered' },
      } as SeamSchedule : null),
      planAhead: () => true,
      level: async () => 1,
      edits: async (ask) => {
        asked.push(ask);
        return { spans: [{ from: ask.entered, to: 40 }, { from: 60, to: ask.leave }] };
      },
    });
    await scheduler.start(0, 0, true);
    context.advance(2);
    timers.tick();
    await settle();

    expect(asked).toHaveLength(1);
    expect(asked[0]).toMatchObject({ index: 0, entered: 0, leave: 100, duration: 120, recent: [] });
    const [a] = context.madeSources;
    const startedAt = a.started[0].when;
    const half = Math.floor(441 / 2) / RATE;
    // the skip: a second source of A from 60 s, joined at heard 40 s
    const span = context.madeSources.find((source) => source !== a && source.buffer === a.buffer);
    expect(span?.started[0].when).toBeCloseTo(startedAt + 40 - half, 9);
    expect(span?.started[0].offset).toBeCloseTo(60 - half, 9);
    // the clip starts over A's 100 s, which now plays 20 s sooner
    const played = context.madeSources.find((source) => source.buffer?.length === made.channels[0].length);
    expect(played?.started[0].when).toBeCloseTo(startedAt + 80, 9);
    // progress counts heard seconds; the song's own second stays what the waveform shows
    const position = scheduler.position();
    expect(position?.heard?.lengthMs).toBe(100_000);
    expect(position?.heard?.spans.map((one) => one.at)).toEqual([0, 40]);
  });
});
