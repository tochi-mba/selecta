// The notices for other people's work the site ships, written beside the build as
// THIRD-PARTY-NOTICES.txt.
//
// The build minifies away the licence comments in bundled packages, and MIT, BSD, ISC and
// Apache-2.0 all ask that their notice travels with copies. This collects, at build time, the
// licence text of every package in the production closure of package.json (so it can't go stale
// when a dependency moves), plus the two things that aren't packages: the vendored Signalsmith
// Stretch (src/dsp/render/vendor) and the Space Grotesk font (public/fonts). The models carry
// their own notices beside their files (models.vite.ts).

import { readdir, readFile, realpath } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import type { Plugin } from 'vite';

export const NOTICES_FILE = 'THIRD-PARTY-NOTICES.txt';

export type Shipped = { name: string; version: string; licence: string; text: string };

type Manifest = {
  name: string; version: string; license?: string;
  author?: string | { name?: string }; homepage?: string; repository?: string | { url?: string };
  dependencies?: Record<string, string>; optionalDependencies?: Record<string, string>;
};

async function manifest(dir: string): Promise<Manifest> {
  return JSON.parse(await readFile(join(dir, 'package.json'), 'utf8')) as Manifest;
}

/** Where `name` resolves from `from`, the way Node looks: each node_modules going up. */
async function resolvePackage(name: string, from: string): Promise<string | null> {
  for (let dir = from; ; dir = dirname(dir)) {
    try {
      return await realpath(join(dir, 'node_modules', name, 'package.json')).then(dirname);
    } catch { /* not at this level */ }
    if (dirname(dir) === dir) return null;
  }
}

/** For a package that ships no licence file: who wrote it and where its terms are. */
function credit(pkg: Manifest): string {
  const author = typeof pkg.author === 'string' ? pkg.author : pkg.author?.name;
  const source = pkg.homepage ?? (typeof pkg.repository === 'string' ? pkg.repository : pkg.repository?.url);
  const lines = [author && `Copyright (c) ${author}`, source && `Source and full licence text: ${source}`];
  return lines.filter(Boolean).join('\n');
}

async function licenceText(dir: string): Promise<string> {
  const names = (await readdir(dir)).filter((file) => /^(licen[sc]e|copying|notice)/i.test(file)).sort();
  const texts = await Promise.all(names.map((file) => readFile(join(dir, file), 'utf8')));
  return texts.map((text) => text.trim()).join('\n\n');
}

/** Every package the production dependencies pull in, by name. Dev dependencies aren't shipped. */
export async function shippedPackages(root: string): Promise<Shipped[]> {
  const found = new Map<string, Shipped>();
  const waiting: [string, string, boolean][] =
    Object.keys((await manifest(root)).dependencies ?? {}).map((name) => [name, root, true]);
  while (waiting.length > 0) {
    const [name, from, required] = waiting.pop()!;
    const dir = await resolvePackage(name, from);
    if (!dir) {
      if (required) throw new Error(`${name} is not installed: run pnpm install before building`);
      continue;
    }
    const pkg = await manifest(dir);
    const key = `${pkg.name}@${pkg.version}`;
    if (found.has(key)) continue;
    found.set(key, {
      name: pkg.name, version: pkg.version, licence: pkg.license ?? 'not stated',
      text: (await licenceText(dir)) || credit(pkg),
    });
    for (const dependency of Object.keys(pkg.dependencies ?? {})) waiting.push([dependency, dir, true]);
    for (const dependency of Object.keys(pkg.optionalDependencies ?? {})) waiting.push([dependency, dir, false]);
  }
  return [...found.values()].sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version));
}

const RULE = '-'.repeat(78);

const section = (title: string, licence: string, text: string): string =>
  `${RULE}\n${title}\nLicence: ${licence}\n${RULE}\n\n${text || '(The package ships no licence file and names no author; see its licence name above.)'}\n`;

export async function noticesText(root: string): Promise<string> {
  const stretch = await readFile(join(root, 'src/dsp/render/vendor/signalsmith-stretch/LICENSE.txt'), 'utf8');
  const font = await readFile(join(root, 'public/fonts/OFL.txt'), 'utf8');
  const packages = await shippedPackages(root);
  return [
    'Selecta includes the work of other people, used under the licences below.\n'
    + 'The beat and stem models carry their own notices beside their files.\n',
    section('Signalsmith Stretch (time-stretching and pitch-shifting)', 'MIT', stretch.trim()),
    section('Space Grotesk (the typeface, /fonts/space-grotesk-latin.woff2)', 'SIL Open Font License 1.1', font.trim()),
    ...packages.map((pkg) => section(`${pkg.name} ${pkg.version}`, pkg.licence, pkg.text)),
  ].join('\n');
}

export function thirdPartyNotices(root: string): Plugin {
  return {
    name: 'selecta-third-party-notices',
    apply: 'build',
    async generateBundle() {
      this.emitFile({ type: 'asset', fileName: NOTICES_FILE, source: await noticesText(root) });
    },
  };
}
