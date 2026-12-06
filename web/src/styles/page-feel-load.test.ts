import { describe, expect, it } from 'vitest';

/**
 * T-20261130-0241: the feel system's page sheets load with the pages (styles/pageFeel.ts through
 * ui/pageFeelLoad.ts), not with main.tsx, so the sign-in page does not wait for them. That moves
 * them after typography.css and the Cloud root's own sheets, and keeps them before every component
 * sheet a page brings. These checks hold both halves: every root that draws pages loads them first,
 * and no rule of theirs restates a selector of the sheets they now follow, so a tie of equal
 * specificity can never change hands.
 */
type Fs = { readFileSync(path: string, encoding: 'utf8'): string };
const node = (globalThis as unknown as { process: { cwd(): string; getBuiltinModule(id: string): unknown } }).process;
const fs = node.getBuiltinModule('node:fs') as Fs;
const SOURCE = `${node.cwd()}/src/`;
const read = (file: string) => fs.readFileSync(SOURCE + file, 'utf8');

const PAGE_FEEL = ['feel-listen.css', 'feel-library.css', 'feel-rooms.css', 'feel-account.css', 'feel-local.css'];
/** What loads before the page sheets now and loaded after them before: the last shared sheet and
 * the Cloud root's own sheets (cloud/CloudRoot.tsx's static imports). */
const NOW_BEFORE = ['styles/typography.css', 'cloud/connection.css', 'cloud/cloud.css', 'business/business.css'];
/** The roots that draw pages, and the file that loads each. */
const ROOTS: Array<[loader: string, root: string]> = [['RuntimeApp.tsx', 'App'], ['cloud/CloudApp.tsx', 'CloudShell'], ['cloud/CloudApp.tsx', 'CloudSignedIn']];

/** Every selector of every style rule, comments and at-rule preludes left out, spaces squashed. */
function selectors(css: string): string[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '');
  return [...text.matchAll(/([^{};]+)\{/g)]
    .map((match) => match[1].trim())
    .filter((selector) => selector && !selector.startsWith('@') && !/^(from|to|\d+%)/.test(selector))
    .flatMap((selector) => selector.split(/,(?![^(]*\))/))
    .map((one) => one.trim().replace(/\s+/g, ' '));
}

/** A feel selector without its zero-specificity `:where(:root[data-feel...])` scope. */
const unscoped = (selector: string) => selector.replace(/^:where\(:root\[data-feel[^\]]*\]\)\s*/, '');

describe('the feel system page sheets (T-20261130-0241)', () => {
  it('load from styles/pageFeel.ts in their documented order, and not from main.tsx', () => {
    const imports = [...read('styles/pageFeel.ts').matchAll(/^import '\.\/(.+\.css)';$/gm)].map((match) => match[1]);
    expect(imports).toEqual(PAGE_FEEL);
    for (const sheet of PAGE_FEEL) expect(read('main.tsx')).not.toContain(sheet);
  });

  it('come before each root that draws pages, which is only ever loaded with them', () => {
    expect(read('ui/pageFeelLoad.ts')).toContain("import('../styles/pageFeel')");
    for (const [loader, root] of ROOTS) {
      const text = read(loader);
      expect(text, `${loader} loads ${root} with the sheets`).toContain(`withPageFeel(() => import('./${root}'))`);
      expect(text.split(`import('./${root}')`).length - 1, `${loader} loads ${root} only with the sheets`).toBe(1);
    }
    // a static import would put the sheets inside a shared chunk, after sheets that used to follow them
    for (const file of ['App.tsx', 'cloud/CloudSignedIn.tsx', 'cloud/CloudShell.tsx']) expect(read(file)).not.toContain('styles/pageFeel');
  });

  it('restate no selector of the sheets that now load before them', () => {
    const before = new Set(NOW_BEFORE.flatMap((sheet) => selectors(read(sheet))));
    const restated = PAGE_FEEL.flatMap((sheet) => selectors(read(`styles/${sheet}`))
      .filter((selector) => before.has(unscoped(selector)))
      .map((selector) => `${sheet}: ${selector}`));
    expect(restated).toEqual([]);
  });
});
