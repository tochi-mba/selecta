/**
 * The one place tests read files from disk: the repo, web/ and web/src, and the stylesheet scope
 * every static style guard walks (every `.css` under web/src: the local app's shared sheets and every
 * feature-local sheet alike). tokens.css defines the values and is left to the guards that read it
 * on purpose.
 *
 * Vitest hands CSS ?raw imports back empty, so files are read through Node from web/, where vitest
 * runs.
 */
import * as fs from 'node:fs';

export { fs };
/** web/, with a trailing slash. */
export const WEB = `${process.cwd().replace(/\\/g, '/')}/`;
/** web/src/, with a trailing slash. */
export const SOURCE = `${WEB}src/`;
/** The repo root, with a trailing slash. */
export const ROOT = `${WEB}../`;

/** A file under the repo root. */
export const readRepo = (path: string) => fs.readFileSync(ROOT + path, 'utf8');
/** A file under web/. */
export const readWeb = (path: string) => fs.readFileSync(WEB + path, 'utf8');
/** A file under web/src. */
export const readSource = (file: string) => fs.readFileSync(SOURCE + file, 'utf8');

/** Every file under web/src, forward slashes, relative to web/src. */
export const SOURCE_FILES = fs.readdirSync(SOURCE, { recursive: true, encoding: 'utf8' }).map((name) => name.replace(/\\/g, '/')).sort();

/** Every stylesheet under web/src. */
export const ALL_SHEETS = SOURCE_FILES.filter((name) => name.endsWith('.css'));

/** Every stylesheet a component rule may live in: all of them but tokens.css. */
export const COMPONENT_SHEETS = ALL_SHEETS.filter((name) => name !== 'styles/tokens.css');

/** The local app's shared sheets: style.css and every sheet directly in styles/. */
export const APP_SHEETS = ['style.css', ...ALL_SHEETS.filter((name) => /^styles\/[^/]+\.css$/.test(name))];

/** App source (not tests, not the test helpers) of the given extensions. */
export const appSource = (pattern: RegExp) => SOURCE_FILES.filter((name) => pattern.test(name) && !/\.test\.tsx?$/.test(name) && !name.startsWith('test/'));

/** A stylesheet with its comments removed. */
export const readSheet = (file: string) => readSource(file).replace(/\/\*[\s\S]*?\*\//g, '');

export type Rule = { file: string; selector: string; body: string };
/** Every innermost rule (selector and body) of the given sheets, at-rule bodies flattened. */
export function rulesOf(files: readonly string[]): Rule[] {
  return files.flatMap((file) => [...readSheet(file).matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .map((match) => ({ file, selector: match[1].trim().replace(/\s+/g, ' '), body: match[2] })));
}
