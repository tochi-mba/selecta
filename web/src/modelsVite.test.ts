import { mkdir, mkdtemp, readFile, rm, stat, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { createHash } from 'node:crypto';
import { addBeatModel, addStemModel, fetchingModels, partsOf } from '../models.vite';
import stemArtefact from './dsp/stems/artefact.json';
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

  it('downloads only from the fixed release, and refuses a record naming another file', async () => {
    out = await mkdtemp(join(tmpdir(), 'models-'));
    const asked: string[] = [];
    const recording = (async (url: string) => { asked.push(url); return new Response(new Uint8Array(), { status: 404 }); }) as unknown as typeof fetch;
    await expect(addBeatModel(root, out, recording)).rejects.toThrow(/404/);
    expect(asked).toEqual(['https://github.com/tochi-mba/selecta/releases/download/model-beat-this-small0-1/beat-this-small0.onnx']);
    const other = join(out, 'root');
    await mkdir(join(other, 'src/dsp/analysis/beatThis'), { recursive: true });
    await writeFile(join(other, 'src/dsp/analysis/beatThis/artefact.json'), JSON.stringify({ ...artefact, file: 'elsewhere.onnx' }));
    await expect(addBeatModel(other, out, recording)).rejects.toThrow(/names elsewhere.onnx/);
    expect(asked).toHaveLength(1);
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

describe('the stem model in the site build (models.vite.ts)', () => {
  it('downloads only from the fixed release, and refuses a record naming another file', async () => {
    out = await mkdtemp(join(tmpdir(), 'models-'));
    const asked: string[] = [];
    const recording = (async (url: string) => { asked.push(url); return new Response(new Uint8Array(), { status: 404 }); }) as unknown as typeof fetch;
    await expect(addStemModel(root, out, recording)).rejects.toThrow(/404/);
    expect(asked).toEqual(['https://github.com/tochi-mba/selecta/releases/download/model-spleeter-4stems-16k-1/spleeter-4stems-16k.onnx']);
    const other = join(out, 'root');
    await mkdir(join(other, 'src/dsp/stems'), { recursive: true });
    await writeFile(join(other, 'src/dsp/stems/artefact.json'), JSON.stringify({ ...stemArtefact, file: 'elsewhere.onnx' }));
    await expect(addStemModel(other, out, recording)).rejects.toThrow(/names elsewhere.onnx/);
    expect(asked).toHaveLength(1);
  });

  it('writes the recorded file in parts where the browser asks for them, with its MIT notice', async () => {
    out = await mkdtemp(join(tmpdir(), 'models-'));
    const bytes = new Uint8Array(70).map((_, index) => index * 3);
    const sha256 = createHash('sha256').update(bytes).digest('hex');
    const fake = join(out, 'root');
    await mkdir(join(fake, 'src/dsp/stems'), { recursive: true });
    const path = `/models/stems/${stemArtefact.implementation}/${sha256}.onnx`;
    await writeFile(join(fake, 'src/dsp/stems/artefact.json'), JSON.stringify({ ...stemArtefact, sha256, bytes: bytes.length, path, partBytes: 32 }));
    await expect(addStemModel(fake, out, answering(new Uint8Array([1, 2])))).rejects.toThrow(/not the recorded one/);
    await addStemModel(fake, out, answering(bytes));
    const target = join(out, path.replace(/^\//, ''));
    const parts = await Promise.all([0, 1, 2].map((index) => readFile(`${target}.part${index}`)));
    expect(parts.map((part) => part.length)).toEqual([32, 32, 6]);
    expect(Buffer.concat(parts).equals(Buffer.from(bytes))).toBe(true);
    await expect(stat(`${target}.part3`)).rejects.toThrow();
    const notice = await readFile(join(target, '..', 'LICENSE.txt'), 'utf8');
    expect(notice).toMatch(/Spleeter 4stems \(Deezer\)/);
    expect(notice).toMatch(/Copyright \(c\) 2019-present, Deezer SA\./);
    expect(notice).toMatch(/Permission is hereby granted/);
  });

  it('splits only what is over the part size', () => {
    expect(partsOf(new Uint8Array(10), 32)).toHaveLength(1);
    expect(partsOf(new Uint8Array(64), 32)).toHaveLength(2);
    expect(partsOf(new Uint8Array(65))).toHaveLength(1);
  });
});
