import { afterEach, describe, expect, it } from 'vitest';
import { endPageSeparator, pageSeparator } from './shared';

// One stem worker for the page: the prefetcher's splits and the studio's take turns in it. The
// worker is a double that answers each split when told to.

function fakeWorker() {
  const target = new EventTarget();
  const pending: number[] = [];
  let spawned = 0;
  const worker = Object.assign(target, {
    postMessage(message: { type: string; id: number }) {
      if (message.type === 'separate') pending.push(message.id);
    },
    terminate() {},
  });
  const answer = () => {
    const id = pending.shift();
    if (id === undefined) throw new Error('nothing is splitting');
    const event = new MessageEvent('message', { data: { type: 'result', id, backend: 'wasm', implementation: 'x', stems: [] } });
    worker.dispatchEvent(event);
  };
  const spawn = () => {
    spawned += 1;
    return worker as unknown as Worker;
  };
  return { spawn, pending, answer, spawnedCount: () => spawned };
}

const channels = (): [Float32Array, Float32Array] => [new Float32Array(4), new Float32Array(4)];
const tick = () => new Promise((done) => setTimeout(done, 0));

afterEach(() => endPageSeparator());

describe('the page stem worker', () => {
  it('runs one split at a time in one worker, in the order asked', async () => {
    const fake = fakeWorker();
    const first = pageSeparator('a'.repeat(64), fake.spawn);
    const second = pageSeparator('a'.repeat(64), fake.spawn);
    const one = first(channels());
    const two = second(channels());
    await tick();
    expect(fake.pending).toHaveLength(1);
    fake.answer();
    await one;
    await tick();
    expect(fake.pending).toHaveLength(1);
    fake.answer();
    await two;
    expect(fake.spawnedCount()).toBe(1);
  });

  it('lets a caller that stops waiting give up its turn', async () => {
    const fake = fakeWorker();
    const separate = pageSeparator('b'.repeat(64), fake.spawn);
    const running = separate(channels());
    const controller = new AbortController();
    const waiting = separate(channels(), { signal: controller.signal });
    controller.abort();
    await expect(waiting).rejects.toMatchObject({ name: 'AbortError' });
    await tick();
    fake.answer();
    await running;
    await tick();
    // the one that gave up never reached the worker
    expect(fake.pending).toHaveLength(0);
  });
});
