// The browser's models, served from SelectaDJ's own site (docs/engineering/device-beats.md,
// docs/verification/bf-tier3-spleeter-2026-12-01.md).
//
// This repository holds no model weights, so the site's build fetches each file from the release
// that carries it and puts it where the browser asks for it (its `artefact.json` `path`), checked
// against the size and SHA-256 the browser itself verifies, with the model's MIT notice beside
// it. A file over the host's 25 MiB limit is written in parts of `partBytes` at `<path>.part<n>`,
// which the browser joins and verifies (dsp/stems/model.ts). It runs only on Cloudflare Pages
// builds (CF_PAGES=1) or when SELECTA_FETCH_MODELS=1, so a local build or a test run never
// downloads it. Any failure is a warning and the site still builds: without the beat file every
// browser keeps its lighter beat finder (beatThis/gate.ts), and without the stem file the
// splitter reads as not published and songs play whole.

import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, '..');
const RELEASES = 'https://github.com/tochi-mba/selecta/releases/download';

const MIT = (copyright) => `MIT License

Copyright (c) ${copyright}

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

const MODELS = [
  {
    noun: 'beat model',
    record: 'src/dsp/analysis/beatThis/artefact.json',
    release: 'model-beat-this-small0-1',
    notice: `Beat This small0, exported to ONNX for SelectaDJ (https://github.com/CPJKU/beat_this).\n\n${MIT('2024 Institute of Computational Perception, JKU Linz, Austria')}`,
    without: 'browsers keep their lighter beat finder',
  },
  {
    noun: 'stem model',
    record: 'src/dsp/stems/artefact.json',
    release: 'model-spleeter-4stems-16k-1',
    notice: `Spleeter 4stems (Deezer), exported to ONNX for SelectaDJ (https://github.com/deezer/spleeter).\n\n${MIT('2019-present, Deezer SA.')}`,
    without: 'the stem splitter reads as not published and songs play whole',
  },
];

const wanted = process.env.CF_PAGES === '1' || process.env.SELECTA_FETCH_MODELS === '1';

/** The file's parts as the browser asks for them: one piece, or `partBytes` at a time. */
export function partsOf(bytes, partBytes) {
  if (!partBytes || partBytes >= bytes.length) return [bytes];
  const parts = [];
  for (let start = 0; start < bytes.length; start += partBytes) parts.push(bytes.subarray(start, start + partBytes));
  return parts;
}

async function serve(model) {
  const artefact = JSON.parse(await readFile(join(web, model.record), 'utf8'));
  const target = join(web, 'dist', artefact.path.replace(/^\//, ''));
  const response = await fetch(`${RELEASES}/${model.release}/${artefact.file}`, { redirect: 'follow', signal: AbortSignal.timeout(300_000) });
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
  await writeFile(join(dirname(target), 'LICENSE.txt'), model.notice);
  console.log(`${model.noun}: ${artefact.path} (${bytes.length} bytes in ${parts.length} part${parts.length === 1 ? '' : 's'}, sha256 ${sha256})`);
}

async function main() {
  if (!wanted) return;
  for (const model of MODELS) {
    try {
      await serve(model);
    } catch (problem) {
      console.warn(`${model.noun} not added to the site, so ${model.without}: ${problem instanceof Error ? problem.message : problem}`);
    }
  }
}

// a test importing `partsOf` runs this too, and it returns at once without CF_PAGES
void main();
