import { mkdtemp, readFile, rm, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { addBeatModel, fetchingModels } from '../models.vite';
import artefact from './dsp/analysis/beatThis/artefact.json';

const root = join(__dirname, '..');
const local = join(root, '..', 'build', 'beat-this', artefact.file);
let out = '';

afterEach(async () => { if (out) await rm(out, { recursive: true, force: true }); });

const answering = (body: Uint8Array, status = 200) =>
  (async () => new Response(body as BodyInit, { status })) as unknown as typeof fetch;

describe('the beat model in the site build (models.vite.ts)', () => {
  it('fetches only on Cloudflare Pages or when asked', () => {
    expect(fetchingModels({ CF_PAGES: '1' })).toBe(true);
    expect(fetchingModels({ SELECTA_FETCH_MODELS: '1' })).toBe(true);
    expect(fetchingModels({})).toBe(false);
  });

  it('refuses a file that is not the recorded one, and a missing release', async () => {
    out = await mkdtemp(join(tmpdir(), 'models-'));
    await expect(addBeatModel(root, out, answering(new Uint8Array([1, 2, 3])))).rejects.toThrow(/not the recorded one/);
    await expect(addBeatModel(root, out, answering(new Uint8Array(), 404))).rejects.toThrow(/404/);
  });

  it.runIf(Boolean(process.env.SELECTA_LOCAL_BEAT_MODEL))('writes the recorded file where the browser asks for it, with its notice', async () => {
    out = await mkdtemp(join(tmpdir(), 'models-'));
    const bytes = new Uint8Array(await readFile(local));
    await addBeatModel(root, out, answering(bytes));
    const target = join(out, artefact.path.replace(/^\//, ''));
    expect((await stat(target)).size).toBe(artefact.bytes);
    expect(await readFile(join(target, '..', 'LICENSE.txt'), 'utf8')).toMatch(/MIT License/);
  });
});
