// The browser beat model, served from SelectaDJ's own site (docs/engineering/device-beats.md).
//
// This repository holds no model weights, so the site's build fetches the file from the release
// that carries it and puts it where the browser asks for it (`artefact.json` `path`), checked
// against the size and SHA-256 the browser itself verifies, with the model's MIT notice beside
// it. It runs only on Cloudflare Pages builds (CF_PAGES=1) or when SELECTA_FETCH_MODELS=1, so a
// local build or a test run never downloads it. Any failure is a warning and the site still
// builds: without the file every browser keeps its lighter beat finder (beatThis/gate.ts).

import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, '..');
const RELEASE = 'https://github.com/tochi-mba/selecta/releases/download/model-beat-this-small0-1';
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

const wanted = process.env.CF_PAGES === '1' || process.env.SELECTA_FETCH_MODELS === '1';

async function main() {
  if (!wanted) return;
  const artefact = JSON.parse(await readFile(join(web, 'src/dsp/analysis/beatThis/artefact.json'), 'utf8'));
  const target = join(web, 'dist', artefact.path.replace(/^\//, ''));
  const response = await fetch(`${RELEASE}/${artefact.file}`, { redirect: 'follow', signal: AbortSignal.timeout(120_000) });
  if (!response.ok) throw new Error(`the release answered ${response.status}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  if (bytes.length !== artefact.bytes || sha256 !== artefact.sha256) {
    throw new Error(`the file is not the recorded one (${bytes.length} bytes, ${sha256})`);
  }
  await mkdir(dirname(target), { recursive: true });
  await writeFile(target, bytes);
  await writeFile(join(dirname(target), 'LICENSE.txt'), NOTICE);
  console.log(`beat model: ${artefact.path} (${bytes.length} bytes, sha256 ${sha256})`);
}

main().catch((problem) => {
  console.warn(`beat model not added to the site, so browsers keep their lighter beat finder: ${problem instanceof Error ? problem.message : problem}`);
});
