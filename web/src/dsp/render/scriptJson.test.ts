import { describe, expect, it } from 'vitest';
import { lacking, renderScript } from './engine';
import { Curve, needs } from './script';
import type { Stretcher } from './warpStretch';
import { ScriptJsonError, scriptFromDict, scriptFromJson, scriptToDict, scriptToJson } from './scriptJson';

// Scripts as script_json.py writes them (docs/engineering/transition-script-json.md), read from
// the device-render fixtures, which hold the real to_json output of every recipe.

const files = import.meta.glob('../golden/device-render/*.json', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const manifest = JSON.parse(files['../golden/device-render/manifest.json']) as { cases: { name: string; file: string }[] };
const scripts = manifest.cases.map((entry) => ({
  name: entry.name,
  data: (JSON.parse(files[`../golden/device-render/${entry.file}`]) as { script: Record<string, unknown> }).script,
}));

const sameNumbers = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

describe('script JSON', () => {
  for (const { name, data } of scripts) {
    it(`reads and writes back the ${name} script with every number the same double`, () => {
      const script = scriptFromDict(data);
      expect(sameNumbers(scriptToDict(script), data)).toBe(true);
      expect(sameNumbers(scriptToDict(scriptFromJson(scriptToJson(script))), data)).toBe(true);
    });
  }

  it('reads curves in meta, stem sources and the extras of a stem seam', () => {
    const seam = scripts.find((entry) => entry.name === 'stem-seam');
    expect(seam).toBeDefined();
    const script = scriptFromDict(seam!.data);
    expect(script.meta.stem_lanes).toBe(true);
    const gains = script.meta.vocal_gains as Record<string, Curve>;
    expect(gains.a).toBeInstanceOf(Curve);
    expect(script.a.source.role).toBe('stem');
    expect(script.a.source.stem).toBe('drums');
    expect(script.a.windowOrigin).toBe(script.a.source.start);
    expect(script.extras.some((extra) => extra.followsB && extra.source.role === 'mix')).toBe(true);
  });

  it('refuses a schema, a stem, a meta tag or an effect field it does not know', () => {
    const base = scripts[0].data;
    expect(() => scriptFromDict({ ...base, schema: 2 })).toThrow(ScriptJsonError);
    const badStem = structuredClone(base) as Record<string, Record<string, unknown>>;
    badStem.a.source = { song: 1, role: 'stem', stem: 'choir', window: { start: 0, duration: 1 } };
    expect(() => scriptFromDict(badStem)).toThrow(/unknown stem/);
    expect(() => scriptFromDict({ ...base, meta: { odd: { $type: 'array', value: [] } } })).toThrow(/unknown meta type/);
    const badEcho = structuredClone(base) as Record<string, Record<string, unknown>>;
    badEcho.a.echo = { delay_seconds: 0.5, sparkle: 1 };
    expect(() => scriptFromDict(badEcho)).toThrow(/unknown field/);
  });

  it('reads and writes back a key-moved part, which this renderer refuses, and no other part says one', () => {
    const data = structuredClone(scripts[0].data) as Record<string, Record<string, unknown>>;
    expect('key_move' in data.b).toBe(false);
    expect('key_move' in (scriptToDict(scriptFromDict(data)) as Record<string, Record<string, unknown>>).b).toBe(false);
    data.b.key_move = { semitones: 5.0, back: 8.0, fade: 0.04 };
    const script = scriptFromDict(data);
    expect(script.b.keyMove).toEqual({ semitones: 5, back: 8, fade: 0.04 });
    expect(script.a.keyMove).toBeUndefined();
    expect(sameNumbers(scriptToDict(script), data)).toBe(true);
    // only Rubber Band moves a key: refused before any audio is read, never played in the recorded key
    const never = { samples: () => { throw new Error('read audio'); } };
    expect(renderScript(script, never, { id: 'none' } as unknown as Stretcher)).toMatchObject({ status: 'unsupported_here', reason: 'a song moved to another key' });
    const odd = structuredClone(data);
    odd.b.key_move = { semitones: 5, back: 8, glide: 1 };
    expect(() => scriptFromDict(odd)).toThrow(/unknown field/);
  });

  it('reads and writes back a low duck, written only when set, and plays it only on A', () => {
    const data = structuredClone(scripts[0].data) as Record<string, Record<string, unknown>>;
    expect('low_duck' in data.a || 'low_duck' in data.b).toBe(false);
    data.a.low_duck = { start: 1.0, end: 9.0, hits: [1.0, 1.5, 2.0], ramp: 0.5, release: 0.12, depth_db: 3.5, hold: 0.045, lead: 0.002 };
    const script = scriptFromDict(data);
    expect(script.a.lowDuck).toEqual({ start: 1, end: 9, hits: [1, 1.5, 2], ramp: 0.5, release: 0.12, depthDb: 3.5, hold: 0.045, lead: 0.002 });
    expect(script.b.lowDuck).toBeUndefined();
    expect(sameNumbers(scriptToDict(script), data)).toBe(true);
    // A ducks under B's kicks (duck.ts); a duck anywhere else is refused before any audio is read
    expect(lacking(script)).toEqual([]);
    const onB = scriptFromDict({ ...data, b: { ...data.b, low_duck: data.a.low_duck } });
    const never = { samples: () => { throw new Error('read audio'); } };
    expect(renderScript(onB, never, { id: 'none' } as unknown as Stretcher)).toMatchObject({ status: 'unsupported_here', reason: 'the bass ducking under the kicks' });
    const swapped = structuredClone(data);
    (swapped.a.low_duck as Record<string, unknown>).swap = 4.5;
    expect(scriptFromDict(swapped).a.lowDuck?.swap).toBe(4.5);
    expect(sameNumbers(scriptToDict(scriptFromDict(swapped)), swapped)).toBe(true);
    const odd = structuredClone(data);
    (odd.a.low_duck as Record<string, unknown>).sparkle = 1;
    expect(() => scriptFromDict(odd)).toThrow(/unknown field/);
    const short = structuredClone(data);
    delete (short.a.low_duck as Record<string, unknown>).hits;
    expect(() => scriptFromDict(short)).toThrow(/has no hits/);
  });

  it('refuses a part field or a needed effect it does not know, and an effect this renderer cannot play', () => {
    const base = scripts[0].data;
    const oddPart = structuredClone(base) as Record<string, Record<string, unknown>>;
    oddPart.b.sparkle = 1;
    expect(() => scriptFromDict(oddPart)).toThrow(/unknown field sparkle/);
    const meta = (base.meta ?? {}) as Record<string, unknown>;
    expect(() => scriptFromDict({ ...base, meta: { ...meta, requires: ['time_travel'] } })).toThrow(/does not know: time_travel/);
    expect(() => scriptFromDict({ ...base, meta: { ...meta, fx: { time_travel: {} } } })).toThrow(/does not know: time_travel/);
    expect(() => scriptFromDict({ ...base, meta: { ...meta, requires: 'backspin' } })).toThrow(/not a list/);
    const spun = scriptFromDict({ ...base, meta: { ...meta, requires: ['backspin'], fx: { reverse_reverb: { seconds: 1.5 } } } });
    expect([...needs(spun)].sort()).toEqual(['backspin', 'reverse_reverb']);
    expect(lacking(spun)).toEqual(['backspin', 'reverse_reverb']);
    const never = { samples: () => { throw new Error('read audio'); } };
    expect(renderScript(spun, never, { id: 'none' } as unknown as Stretcher)).toMatchObject({ status: 'unsupported_here', reason: 'a backspin and a reverse swell' });
    expect(lacking(scriptFromDict(base))).toEqual([]);
  });

  it('writes a value that is not finite in its tagged form and reads it back', () => {
    const script = scriptFromDict(scripts[0].data);
    script.quietAllowed = Infinity;
    const written = scriptToDict(script) as Record<string, unknown>;
    expect(written.quiet_allowed).toEqual({ $type: 'float', value: 'inf' });
    expect(scriptFromDict(written).quietAllowed).toBe(Infinity);
  });
});
