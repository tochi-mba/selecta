// The feature-flag registry (../src/selecta/flags/*.json) is written for the server, the docs and
// the tests: every flag carries its label, what it is about, its routes, CLI commands and owner.
// The site only ever asks two things of it: which flags exist, and whether one says
// `"default": false` (src/flags.ts, cloud/welcome/landingFlags.ts, cloud/stems/flag.ts). So the
// build keeps just that, and the rest (about 130 KB of words in the first download) stays out.
//
// Unit tests and the browser tests that import src/flags.ts in Node read the whole registry: this
// plugin is only in the Vite configs that build or serve the site.

import type { Plugin } from 'vite';

const REGISTRY_FILE = /\/src\/selecta\/flags\/[a-z_]+\.json$/;

type Area = { area?: string; flags?: Record<string, { default?: boolean }> };

/** One registry file, cut down to what the site reads. Anything that is not a registry stays as it is. */
export function slimRegistry(source: string): string {
  const parsed = JSON.parse(source) as Area;
  if (!parsed || typeof parsed.flags !== 'object' || parsed.flags === null) return source;
  const flags = Object.fromEntries(
    Object.entries(parsed.flags).map(([id, spec]) => [id, spec?.default === false ? { default: false } : {}]),
  );
  return JSON.stringify({ area: parsed.area, flags });
}

export function slimFlagRegistry(): Plugin {
  return {
    name: 'selecta-slim-flag-registry',
    enforce: 'pre',
    transform(code, id) {
      const path = id.split('?')[0].split('\\').join('/');
      if (!REGISTRY_FILE.test(path)) return null;
      return { code: slimRegistry(code), map: null };
    },
  };
}
