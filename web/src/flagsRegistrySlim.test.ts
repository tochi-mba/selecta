// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { slimRegistry } from '../flags.vite';
import { FLAG_IDS, REGISTRY } from './flags';

const DIR = join(import.meta.dirname, '..', '..', 'src', 'selecta', 'flags');
const FILES = readdirSync(DIR).filter((name) => name.endsWith('.json'));

describe('the flag registry the site ships', () => {
  it('keeps every flag and every default, and nothing else', () => {
    const ids: string[] = [];
    for (const name of FILES) {
      const whole = JSON.parse(readFileSync(join(DIR, name), 'utf8')) as { area: string; flags: Record<string, { default?: boolean }> };
      const slim = JSON.parse(slimRegistry(JSON.stringify(whole))) as typeof whole;
      expect(slim.area, name).toBe(whole.area);
      expect(Object.keys(slim.flags), name).toEqual(Object.keys(whole.flags));
      for (const [id, spec] of Object.entries(whole.flags)) {
        expect(slim.flags[id], id).toEqual(spec.default === false ? { default: false } : {});
        ids.push(id);
      }
    }
    expect(ids.sort()).toEqual([...FLAG_IDS].sort());
  });

  it('is much smaller than the registry the server reads', () => {
    const whole = FILES.reduce((sum, name) => sum + readFileSync(join(DIR, name), 'utf8').length, 0);
    const slim = FILES.reduce((sum, name) => sum + slimRegistry(readFileSync(join(DIR, name), 'utf8')).length, 0);
    expect(slim).toBeLessThan(whole / 5);
  });

  it('leaves a file that is not a registry alone', () => {
    expect(slimRegistry('{"name":"x"}')).toBe('{"name":"x"}');
  });

  // The slim copy holds only `default`. Site code that starts reading another field of REGISTRY
  // would get undefined in the built site and the right value in tests: this catches it.
  it('is only ever asked for a default by the site', () => {
    const src = join(import.meta.dirname);
    const offenders: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) { walk(path); continue; }
        if (!/\.tsx?$/.test(entry.name) || /\.test\.tsx?$/.test(entry.name) || path === join(src, 'flags.ts')) continue;
        const text = readFileSync(path, 'utf8');
        for (const match of text.matchAll(/REGISTRY\[[^\]]+\]\)?(?: as \{[^}]*\}\))?\.(\w+)/g)) {
          if (match[1] !== 'default') offenders.push(`${path}: .${match[1]}`);
        }
      }
    };
    walk(src);
    expect(offenders).toEqual([]);
    expect(Object.keys(REGISTRY).length).toBeGreaterThan(80);
  });
});
