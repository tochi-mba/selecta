import type { Page } from '@playwright/test';
import { build } from 'vite';

/** A test entry in this folder, bundled once as one script whose exports end up on `window[name]`,
 * so a blank page can run the shipped code against the browser's own storage. */
export async function bundleOf(entry: string, name: string): Promise<string> {
  const built = await build({
    configFile: false,
    logLevel: 'silent',
    // a library build leaves process.env.NODE_ENV in place, and a page has no `process`
    define: { 'process.env.NODE_ENV': JSON.stringify('production') },
    build: {
      write: false,
      minify: false,
      lib: { entry: new URL(entry, import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'), formats: ['iife'], name },
    },
  });
  const outputs = (Array.isArray(built) ? built : [built]) as { output: { code?: string; isEntry?: boolean }[] }[];
  // only the page's own script: a worker the code pulls in is its own file
  const code = outputs[0].output.filter((chunk) => chunk.isEntry).map((chunk) => chunk.code ?? '').join('\n');
  // loaded as a module (the code can still read import.meta for a worker's address, which a classic
  // script cannot parse), where a top-level var stays inside the module: so the name is set by hand
  return `${code}\nglobalThis.${name} = ${name};\n`;
}

/** Run a bundle in the page, and fail with the page's own error when it did not run. */
export async function loadBundle(page: Page, code: string, name: string) {
  const errors: string[] = [];
  const heard = (error: Error) => errors.push(error.message);
  page.on('pageerror', heard);
  await page.addScriptTag({ content: code, type: 'module' });
  const ran = await page.waitForFunction((key) => key in globalThis, name, { timeout: 10_000 }).then(() => true, () => false);
  page.off('pageerror', heard);
  if (!ran) throw new Error(`${name} did not load: ${errors.join('; ') || 'the page reported no error'}`);
}
