import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const motion = vi.hoisted(() => ({ on: true }));
vi.mock('../feel/root', () => ({ feelOn: () => motion.on }));

import { prefs, reloadPrefs } from '../state/prefs';
import { chooseDensity } from './densityMorph';

/** T-20261125-7004: a density change is one view transition when the feel's motion is on. */

function stubTransition() {
  let finish: () => void = () => {};
  const finished = new Promise<void>((resolve) => { finish = resolve; });
  const start = vi.fn((update: () => void) => { update(); return { finished }; });
  Object.defineProperty(document, 'startViewTransition', { configurable: true, value: start });
  return { start, finish: () => finish(), finished };
}

beforeEach(() => {
  localStorage.clear();
  reloadPrefs();
  motion.on = true;
});

afterEach(() => {
  Reflect.deleteProperty(document, 'startViewTransition');
  delete document.documentElement.dataset.nav;
  delete document.documentElement.dataset.densityMorph;
});

describe('chooseDensity', () => {
  it('changes the rows inside one view transition, marked for its own styles until it ends', async () => {
    const { start, finish, finished } = stubTransition();
    chooseDensity('compact');
    expect(start).toHaveBeenCalledOnce();
    expect(prefs().density).toBe('compact');
    expect(document.documentElement.dataset.density).toBe('compact');
    expect(document.documentElement.dataset.densityMorph).toBe('');
    finish();
    await finished;
    await Promise.resolve();
    expect(document.documentElement.dataset.densityMorph).toBeUndefined();
  });

  it('changes at once with the motion off, without the API, or while a page transition runs', () => {
    const { start } = stubTransition();
    motion.on = false;
    chooseDensity('compact');
    expect(prefs().density).toBe('compact');
    motion.on = true;
    document.documentElement.dataset.nav = 'forward';
    chooseDensity('comfortable');
    expect(prefs().density).toBe('comfortable');
    expect(start).not.toHaveBeenCalled();
    delete document.documentElement.dataset.nav;
    Reflect.deleteProperty(document, 'startViewTransition');
    chooseDensity('compact');
    expect(prefs().density).toBe('compact');
    expect(document.documentElement.dataset.densityMorph).toBeUndefined();
  });

  it('does nothing when the rows are already that size', () => {
    const { start } = stubTransition();
    chooseDensity('comfortable');
    expect(start).not.toHaveBeenCalled();
  });
});
