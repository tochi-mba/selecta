import { afterEach, describe, expect, it } from 'vitest';
import { createEngineContext, isUnsupported } from './context';
import { buildGraph } from './graph';
import { createScheduler, LoadedTrack } from './scheduler';
import { confirmDeviceOutput, createEngineStore, keepSoundWhenHidden, registerDeviceOutputStore, resetDeviceOutputForTests } from './state';
import { bufferOfSeconds, FakeAudioBuffer, FakeAudioContext, FakeDocument, FakeEvents, manualTimers, settle } from '../test/audio';

// devices.background_play in the engine: the scheduler keeps time on the audio clock as well as
// on timers, a refused wake is said as an interruption and a working one ends it, and a hidden tab
// stops counting as evidence while the page says its sound outlives hiding.

afterEach(() => {
  keepSoundWhenHidden(null);
  resetDeviceOutputForTests();
});

/** A scheduler over fakes whose context can make the one-sample alarm buffers. */
const rig = (tracks: number[], { background = true, wakes = [true] }: { background?: boolean; wakes?: boolean[] } = {}) => {
  const context = new FakeAudioContext();
  Object.assign(context, { createBuffer: (channels: number, length: number, rate: number) => new FakeAudioBuffer(channels, length, rate) });
  const graph = buildGraph(context as unknown as BaseAudioContext);
  const store = createEngineStore();
  const timers = manualTimers();
  const answers = [...wakes];
  const loaded = (index: number): LoadedTrack => (tracks[index] === undefined ? { kind: 'missing' } : { kind: 'buffer', buffer: bufferOfSeconds(tracks[index]) as unknown as AudioBuffer });
  const scheduler = createScheduler({
    graph,
    store,
    load: (index) => Promise.resolve(loaded(index)),
    hold: () => context.suspend(),
    wake: async () => {
      const woken = answers.length > 1 ? answers.shift()! : answers[0];
      if (woken) await context.resume();
      return woken;
    },
    timers,
    background: () => background,
  });
  /** The alarms: sources playing a single sample. */
  const alarms = () => context.madeSources.filter((source) => source.buffer?.length === 1);
  return { context, store, timers, scheduler, alarms };
};

describe('keeping time on the audio clock', () => {
  it('sets an alarm at the hand-over, which brings the next song in with no timer at all', async () => {
    const { context, store, scheduler, alarms } = rig([10, 8]);
    await scheduler.start(0, 0, true);
    await settle();
    const [alarm] = alarms();
    expect(alarm).toBeDefined();
    // the next song meets this one on its last 30 ms: the alarm is on that moment
    expect(alarm.started[0].when).toBeCloseTo(0.05 + 10 - 0.03, 3);
    let told = 0;
    store.subscribe(() => { told += 1; });
    context.advance(10.1);
    alarm.end();
    expect(scheduler.position()?.index).toBe(1);
    // the page and the lock screen hear of the new song from the store, not from a timer
    expect(told).toBeGreaterThan(0);
  });

  it('sets the next alarm for the end of the set and comes to rest there', async () => {
    const { context, store, scheduler, alarms } = rig([10]);
    await scheduler.start(0, 0, true);
    await settle();
    const end = alarms().at(-1)!;
    expect(end.started[0].when).toBeGreaterThan(10);
    context.advance(10.2);
    end.end();
    expect(store.get().phase).toBe('idle');
  });

  it('makes no alarms with the flag off, as before', async () => {
    const { scheduler, alarms } = rig([10, 8], { background: false });
    await scheduler.start(0, 0, true);
    await settle();
    expect(alarms()).toHaveLength(0);
  });

  it('lets an alarm go when the music stops', async () => {
    const { scheduler, alarms } = rig([10, 8]);
    await scheduler.start(0, 0, true);
    await settle();
    const [alarm] = alarms();
    scheduler.stop(0);
    expect(alarm.stopped.length).toBeGreaterThan(0);
    expect(alarm.onended).toBeNull();
  });
});

describe('a wake the browser refuses', () => {
  it('says the output is interrupted, and a wake that works ends that', async () => {
    const { store, scheduler } = rig([10], { wakes: [false, true] });
    await scheduler.start(0, 0, true);
    expect(store.get().phase).toBe('idle');
    expect(store.get().output).toEqual({ status: 'interrupted' });
    await scheduler.start(0, 0, true);
    expect(store.get().phase).toBe('playing');
    expect(store.get().output).toEqual({ status: 'output_unverified' });
  });

  it('gives back the person\'s own confirmation once the sound is back', async () => {
    const { store, scheduler } = rig([10], { wakes: [false, true] });
    registerDeviceOutputStore(store);
    confirmDeviceOutput(42);
    await scheduler.start(0, 0, true);
    expect(store.get().output).toEqual({ status: 'interrupted' });
    await scheduler.start(0, 0, true);
    expect(store.get().output).toEqual({ status: 'verified_at', at: 42 });
  });

  it('leaves the output alone with the flag off, as before', async () => {
    const { store, scheduler } = rig([10], { background: false, wakes: [false] });
    await scheduler.start(0, 0, true);
    expect(store.get().output).toEqual({ status: 'output_unverified' });
  });
});

describe('a hidden tab', () => {
  const open = () => {
    const store = createEngineStore();
    const fake = new FakeAudioContext();
    const watchedDocument = new FakeDocument();
    const made = createEngineContext({ fromUserGesture: true, store, create: () => fake as unknown as AudioContext, watchDocument: watchedDocument, watchMediaDevices: new FakeEvents() });
    if (isUnsupported(made)) throw new Error('refused');
    store.confirmHeard(10);
    store.set({ phase: 'playing' });
    return { store, fake, watchedDocument };
  };

  it('is no evidence while the page says its sound outlives hiding', () => {
    keepSoundWhenHidden(() => true);
    const { store, watchedDocument } = open();
    watchedDocument.visibilityState = 'hidden';
    watchedDocument.fire('visibilitychange');
    expect(store.get().output).toEqual({ status: 'verified_at', at: 10 });
  });

  it('still reports a context the system suspends while hidden', () => {
    keepSoundWhenHidden(() => true);
    const { store, fake, watchedDocument } = open();
    watchedDocument.visibilityState = 'hidden';
    watchedDocument.fire('visibilitychange');
    fake.setState('suspended');
    expect(store.get().output).toEqual({ status: 'interrupted' });
  });

  it('is uncertain as before without the rule', () => {
    const { store, watchedDocument } = open();
    watchedDocument.visibilityState = 'hidden';
    watchedDocument.fire('visibilitychange');
    expect(store.get().output).toEqual({ status: 'uncertain' });
  });
});
