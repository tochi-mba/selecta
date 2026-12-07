// The list of the app's own scripts and styles, written beside the build as shell-files.json.
//
// Cloud's app-shell worker (public/cloud-sw.js, `cloud.offline_shell`) keeps the files a page has
// loaded. A page never opened while online (Make a Mix's shared parts, the Account page) would
// then fail to open offline, so the worker also reads this list and keeps every file on it. Only
// hashed scripts and styles go on the list: never models, audio or anything else large.

import type { Plugin } from 'vite';

export const SHELL_FILES = 'shell-files.json';

export function shellFiles(): Plugin {
  return {
    name: 'selecta-shell-files',
    apply: 'build',
    generateBundle(_options, bundle) {
      const files = Object.keys(bundle)
        .filter((name) => name.startsWith('assets/') && /\.(js|css)$/.test(name))
        .sort()
        .map((name) => `/${name}`);
      this.emitFile({ type: 'asset', fileName: SHELL_FILES, source: `${JSON.stringify({ files }, null, 1)}\n` });
    },
  };
}
