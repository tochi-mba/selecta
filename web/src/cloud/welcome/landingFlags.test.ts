import { afterEach, describe, expect, it, vi } from 'vitest';
import { REGISTRY, setFlags } from '../../flags';
import { askLandingFlags, landingAnswers, landingFlagOn, LANDING_FLAGS, setLandingFlags } from './landingFlags';

const answering = (body: unknown, ok = true) => vi.fn(async (_url: string) => ({ ok, json: async () => body }) as Response);

describe('the landing page’s flags, decided before anyone signs in', () => {
  afterEach(() => {
    setLandingFlags(null);
    setFlags(null);
  });

  it('names real flags that are Cloud-only and say where they are decided', () => {
    for (const id of LANDING_FLAGS) {
      const spec = REGISTRY[id] as { modes?: string[]; about: string };
      expect(spec.modes, id).toEqual(['cloud']);
      expect(spec.about, id).toContain('Decided before anyone is signed in');
    }
  });

  it('has every feature off until the service has answered', () => {
    for (const id of LANDING_FLAGS) expect(landingFlagOn(id)).toBe(false);
  });

  it('asks /api/status once and takes each answer as the service gives it', async () => {
    const get = answering({ mode: 'cloud', flags: { 'cloud.try_blend': false, 'cloud.welcome_jobs': true, 'cloud.welcome_prices': true, 'cloud.welcome_durability': true, 'cloud.welcome_promises': true } });
    await Promise.all([askLandingFlags(get as unknown as typeof fetch), askLandingFlags(get as unknown as typeof fetch)]);
    await askLandingFlags(get as unknown as typeof fetch);
    expect(get).toHaveBeenCalledTimes(1);
    expect(String(get.mock.calls[0][0])).toMatch(/\/api\/status$/);
    expect(landingFlagOn('cloud.try_blend')).toBe(false);
    expect(landingFlagOn('cloud.welcome_jobs')).toBe(true);
    expect(landingFlagOn('cloud.welcome_prices')).toBe(true);
  });

  it.each([
    ['an older service that names no flags', () => answering({ mode: 'cloud' })],
    ['a service that answers with an error', () => answering({}, false)],
    ['a service that cannot be reached', () => vi.fn(async () => { throw new Error('offline'); })],
  ])('falls back to each flag’s registry default for %s', async (_name, make) => {
    await askLandingFlags(make() as unknown as typeof fetch);
    for (const id of LANDING_FLAGS) expect(landingFlagOn(id), id).toBe((REGISTRY[id] as { default?: boolean }).default !== false);
  });

  it('reads only true and false, and only for the flags it knows', () => {
    const said = landingAnswers({ 'cloud.try_blend': 'yes', 'cloud.welcome_prices': false, lucy: false });
    expect(Object.keys(said)).toEqual([...LANDING_FLAGS]);
    expect(said['cloud.try_blend']).toBe(true);
    expect(said['cloud.welcome_prices']).toBe(false);
    expect(landingAnswers(null)).toEqual(landingAnswers({}));
  });

  it('never overrules the one flag read: a flag the page’s own source says is off stays off', () => {
    setLandingFlags({ 'cloud.try_blend': true });
    expect(landingFlagOn('cloud.try_blend')).toBe(true);
    setFlags({ 'cloud.try_blend': false });
    expect(landingFlagOn('cloud.try_blend')).toBe(false);
  });
});
