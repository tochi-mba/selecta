import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import type { Plugin } from 'vite';

// The browser's models, served from SelectaDJ's own site: the beat model
// (docs/engineering/device-beats.md) and the stem model, Spleeter 4 stems
// (docs/verification/bf-tier3-spleeter-2026-12-01.md).
//
// This repository holds no model weights, so the site's build fetches the file from the release
// that carries it and puts it where the browser asks for it (`artefact.json` `path`), checked
// against the size and SHA-256 the browser itself verifies, with the model's MIT notice beside
// it. As a Vite plugin it runs however the build is started. It acts only on Cloudflare Pages
// builds (CF_PAGES=1) or with SELECTA_FETCH_MODELS=1, so a local build or a test run never
// downloads it. Any failure is a warning and the site still builds: without the beat file every
// browser keeps its lighter beat finder (dsp/analysis/beatThis/gate.ts), and without the stem file
// the splitter reads as not published and songs play whole (dsp/stems/model.ts). The stem file is
// over the host's 25 MiB limit, so it is written in parts of `partBytes` at `<path>.part<n>`,
// which the browser joins and verifies by SHA-256.

// The release and its file are fixed here, not read from artefact.json, so the build only ever
// downloads from this one address; a record naming any other file is refused.
const FILE = 'beat-this-small0.onnx';
const SOURCE = `https://github.com/tochi-mba/selecta/releases/download/model-beat-this-small0-1/${FILE}`;
const NOTICE = `Beat This small0, exported to ONNX for SelectaDJ (https://github.com/CPJKU/beat_this).

MIT License

Copyright (c) 2024 Institute of Computational Perception, JKU Linz, Austria

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
`;

const STEM_FILE = 'spleeter-4stems-16k.onnx';
const STEM_SOURCE = `https://github.com/tochi-mba/selecta/releases/download/model-spleeter-4stems-16k-1/${STEM_FILE}`;
const STEM_NOTICE = `Spleeter 4stems (Deezer), exported to ONNX for SelectaDJ (https://github.com/deezer/spleeter).

MIT License

Copyright (c) 2019-present, Deezer SA.

${NOTICE.split('\n').slice(6).join('\n')}`;

type Artefact = { file: string; path: string; bytes: number; sha256: string; partBytes?: number };

export const fetchingModels = (env: NodeJS.ProcessEnv = process.env): boolean =>
  env.CF_PAGES === '1' || env.SELECTA_FETCH_MODELS === '1';

/** Fetch the beat model into `outDir`, checked, with its notice. Returns what was written. */
export async function addBeatModel(root: string, outDir: string, fetcher: typeof fetch = fetch): Promise<string> {
  const artefact = JSON.parse(await readFile(join(root, 'src/dsp/analysis/beatThis/artefact.json'), 'utf8')) as Artefact;
  if (artefact.file !== FILE) throw new Error(`artefact.json names ${artefact.file}, but the release carries ${FILE}`);
  const target = join(outDir, artefact.path.replace(/^\//, ''));
  const response = await fetcher(SOURCE, { redirect: 'follow', signal: AbortSignal.timeout(120_000) });
  if (!response.ok) throw new Error(`the release answered ${response.status}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  if (bytes.length !== artefact.bytes || sha256 !== artefact.sha256) {
    throw new Error(`the file is not the recorded one (${bytes.length} bytes, ${sha256})`);
  }
  await mkdir(dirname(target), { recursive: true });
  await writeFile(target, bytes);
  await writeFile(join(dirname(target), 'LICENSE.txt'), NOTICE);
  return `${artefact.path} (${bytes.length} bytes, sha256 ${sha256})`;
}

/** The file's pieces as the browser asks for them: whole, or `partBytes` at a time. */
export function partsOf(bytes: Uint8Array, partBytes?: number): Uint8Array[] {
  if (!partBytes || partBytes <= 0 || partBytes >= bytes.length) return [bytes];
  const parts: Uint8Array[] = [];
  for (let start = 0; start < bytes.length; start += partBytes) parts.push(bytes.subarray(start, start + partBytes));
  return parts;
}

/** Fetch the stem model into `outDir` in its parts, checked, with its notice. */
export async function addStemModel(root: string, outDir: string, fetcher: typeof fetch = fetch): Promise<string> {
  const artefact = JSON.parse(await readFile(join(root, 'src/dsp/stems/artefact.json'), 'utf8')) as Artefact;
  if (artefact.file !== STEM_FILE) throw new Error(`artefact.json names ${artefact.file}, but the release carries ${STEM_FILE}`);
  const target = join(outDir, artefact.path.replace(/^\//, ''));
  const response = await fetcher(STEM_SOURCE, { redirect: 'follow', signal: AbortSignal.timeout(300_000) });
  if (!response.ok) throw new Error(`the release answered ${response.status}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  if (bytes.length !== artefact.bytes || sha256 !== artefact.sha256) {
    throw new Error(`the file is not the recorded one (${bytes.length} bytes, ${sha256})`);
  }
  await mkdir(dirname(target), { recursive: true });
  const parts = partsOf(bytes, artefact.partBytes);
  if (parts.length === 1) await writeFile(target, bytes);
  else await Promise.all(parts.map((part, index) => writeFile(`${target}.part${index}`, part)));
  await writeFile(join(dirname(target), 'LICENSE.txt'), STEM_NOTICE);
  return `${artefact.path} (${bytes.length} bytes in ${parts.length} parts, sha256 ${sha256})`;
}

export function stemModel(root: string): Plugin {
  let outDir: string | null = null;
  return {
    name: 'selecta-stem-model',
    apply: 'build',
    configResolved(config) {
      outDir = resolve(config.root, config.build.outDir);
    },
    async closeBundle() {
      if (!outDir || !fetchingModels()) return;
      try {
        console.log(`stem model: ${await addStemModel(root, outDir)}`);
      } catch (problem) {
        console.warn(`stem model not added to the site, so the splitter reads as not published and songs play whole: ${problem instanceof Error ? problem.message : problem}`);
      }
    },
  };
}

export function beatModel(root: string): Plugin {
  let outDir: string | null = null;
  return {
    name: 'selecta-beat-model',
    apply: 'build',
    configResolved(config) {
      outDir = resolve(config.root, config.build.outDir);
    },
    async closeBundle() {
      if (!outDir || !fetchingModels()) return;
      try {
        console.log(`beat model: ${await addBeatModel(root, outDir)}`);
      } catch (problem) {
        console.warn(`beat model not added to the site, so browsers keep their lighter beat finder: ${problem instanceof Error ? problem.message : problem}`);
      }
    },
  };
}
