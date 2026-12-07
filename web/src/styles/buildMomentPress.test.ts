import { describe, expect, it } from 'vitest';
import { fs, SOURCE } from '../test/sheets';

// T-20261206-66fc: polish.css resets a pressed button's transform (button:active { transform:
// none }). A build-moment song placed with transform lost its centring while held, jumping half
// its size, so a release near its edge missed it. Placed with the translate property, the press
// reset leaves it where it is.
const css = fs.readFileSync(`${SOURCE}styles/feel-listen.css`, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

function rules(selectorPart: string): string[] {
  return [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter((match) => match[1].includes(selectorPart))
    .map((match) => match[2]);
}

function keyframes(name: string): string {
  const start = css.indexOf(`@keyframes ${name}`);
  expect(start).toBeGreaterThanOrEqual(0);
  let depth = 0;
  for (let at = css.indexOf('{', start); at < css.length; at++) {
    if (css[at] === '{') depth++;
    if (css[at] === '}' && --depth === 0) return css.slice(start, at);
  }
  return css.slice(start);
}

describe('a build-moment song stays still while pressed (T-20261206-66fc)', () => {
  it('is placed and moved with translate and scale, never transform', () => {
    const found = rules('build-moment-node');
    expect(found.length).toBeGreaterThan(0);
    for (const body of found) expect(body).not.toMatch(/(^|[;\s])transform\s*:/);
    expect(found.join(';')).toMatch(/translate:\s*-50% -50%/);
    expect(keyframes('bm-node-in')).not.toMatch(/transform\s*:/);
  });

  it('is still what the pressed-button reset touches, so that reset cannot move it', () => {
    const polish = fs.readFileSync(`${SOURCE}styles/polish.css`, 'utf8');
    expect(polish).toMatch(/button:active:not\(:disabled\)\s*\{\s*transform:\s*none;/);
  });
});
