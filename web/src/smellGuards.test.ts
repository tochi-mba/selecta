import { describe, expect, it } from 'vitest';
import { appSource, fs, readSource, ROOT, SOURCE_FILES } from './test/sheets';

/**
 * Guards for the 6 Dec 2026 smell audit (docs/engineering/code-smell-audit-2026-12.md,
 * T-20261206-6b90), so what it cleared does not come back:
 * - an empty catch hides a failure unless it says why nothing should happen, so every one in app
 *   source has a comment on its line or the line above (T-20261206-c991);
 * - an export that no other file names is either dead code (T-20261206-7502) or a name only its
 *   own file uses, which hides the module's real surface (T-20261207-113e). A name a test, a browser
 *   spec or a config file uses counts as named, since state seams and registers read only by tests
 *   are kept on purpose.
 * No list of entry points or files loaded by name is needed: an entry point exports nothing, and a
 * page loaded with import() is named where it is loaded (`m.Page`).
 */

const APP = appSource(/\.tsx?$/).filter((file) => !file.endsWith('.d.ts'));

const EMPTY_CATCH = /catch\s*(?:\([^)]*\))?\s*\{\s*\}|\.catch\(\s*\(\s*\w*\s*\)\s*=>\s*(?:\{\s*\}|undefined|null|void 0)\s*\)/g;
const SAYS_WHY_HERE = /\/\/|\/\*/;
const SAYS_WHY_ABOVE = /^(?:\/\/|\/\*|\*)/;

/** Lines (from 1) of the empty catches in `text` with no comment on their line or the line above. */
function bareCatches(text: string): number[] {
  const lines = text.split('\n');
  const bare: number[] = [];
  let line = 0;
  let from = 0;
  for (const match of text.matchAll(EMPTY_CATCH)) {
    for (let at = from; at < match.index; at += 1) if (text.charCodeAt(at) === 10) line += 1;
    from = match.index;
    const above = line > 0 ? lines[line - 1].trim() : '';
    if (!SAYS_WHY_HERE.test(lines[line]) && !SAYS_WHY_ABOVE.test(above)) bare.push(line + 1);
  }
  return bare;
}

describe('empty catches', () => {
  it('tells a bare catch from one that says why', () => {
    const sample = [
      'try { a(); } catch {}',
      'try { a(); } catch { /* a reason */ }',
      'void p.catch(() => undefined);',
      'void p.catch(() => null); // a reason',
      '// a reason on the line above',
      'void p.catch(() => {});',
      'void p.catch((error) => report(error));',
    ].join('\n');
    expect(bareCatches(sample)).toEqual([1, 3]);
  });

  it('every empty catch in app source says why nothing should happen', () => {
    const bare = APP.flatMap((file) => bareCatches(readSource(file)).map((line) => `${file}:${line}`));
    expect(bare).toEqual([]);
  });
});

describe('error text', () => {
  it('reads a thrown value through errors.ts:errorText, never a cast that is wrong when something other than an Error is thrown (T-20261207-7d93)', () => {
    const casts = APP.filter((file) => /as Error\)\.message/.test(readSource(file)));
    expect(casts).toEqual([]);
  });
});

const EXPORTED =/^export\s+(?:async\s+)?(?:const|let|function\*?|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)/gm;
const WORD = /[A-Za-z_$][\w$]*/g;
const WEB = `${ROOT}web/`;

/** Every TypeScript file outside app source that may name an export: tests, test helpers, the
 * browser specs and the build's own config files. */
function otherTexts(): string[] {
  const tests = SOURCE_FILES.filter((file) => /\.tsx?$/.test(file) && !APP.includes(file)).map(readSource);
  const specs = ['e2e', 'e2e-cloud'].flatMap((dir) => (fs.existsSync(WEB + dir) ? fs.readdirSync(WEB + dir, { recursive: true }) : [])
    .map((name) => `${dir}/${name.replace(/\\/g, '/')}`)
    .filter((name) => /\.tsx?$/.test(name))
    .map((name) => fs.readFileSync(WEB + name, 'utf8')));
  const configs = (fs as unknown as { readdirSync(path: string): string[] }).readdirSync(WEB)
    .filter((name) => /\.m?ts$/.test(name))
    .map((name) => fs.readFileSync(WEB + name, 'utf8'));
  return [...tests, ...specs, ...configs];
}

describe('exports', () => {
  it('every export in app source is named by another file', () => {
    const texts = new Map(APP.map((file) => [file, readSource(file)]));
    const wordsOf = (text: string) => new Set(text.match(WORD) ?? []);
    const appWords = new Map([...texts].map(([file, text]) => [file, wordsOf(text)]));
    const otherWords = wordsOf(otherTexts().join(' '));
    const ownOnly: string[] = [];
    for (const [file, text] of texts) {
      for (const [, name] of text.matchAll(EXPORTED)) {
        const named = otherWords.has(name) || [...appWords].some(([other, words]) => other !== file && words.has(name));
        if (!named) ownOnly.push(`${file}: ${name}`);
      }
    }
    expect(ownOnly).toEqual([]);
  });
});
