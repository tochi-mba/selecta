import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import type { Plugin } from 'vite';

// The browser beat model, served from SelectaDJ's own site (docs/engineering/device-beats.md).
//
// This repository holds no model weights, so the site's build fetches the file from the release
// that carries it and puts it where the browser asks for it (`artefact.json` `path`), checked
// against the size and SHA-256 the browser itself verifies, with the model's MIT notice beside
// it. As a Vite plugin it runs however the build is started. It acts only on Cloudflare Pages
// builds (CF_PAGES=1) or with SELECTA_FETCH_MODELS=1, so a local build or a test run never
// downloads it. Any failure is a warning and the site still builds: without the file every
// browser keeps its lighter beat finder (dsp/analysis/beatThis/gate.ts).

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

type Artefact = { file: string; path: string; bytes: number; sha256: string };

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
