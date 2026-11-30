import { describe, expect, it } from 'vitest';
import { COMPONENT_SHEETS, readSheet } from '../test/sheets';

/**
 * Multi-device hover safety guard:
 * Every `:hover` rule across web/src must be guarded inside `@media (hover: hover) and (pointer: fine)`
 * so touch phones and tablets never get stuck hover states on tap.
 *
 * Resting-state exclusions like `:not(:hover)` (which only clear a resting property) are allowed
 * outside the hover media query.
 */

type ScopedRule = { file: string; selector: string; media: string[] };

/** Walk a comment-stripped stylesheet tracking nested `@media` headers for every rule block. */
function scopedRules(file: string, css: string): ScopedRule[] {
  const out: ScopedRule[] = [];
  const stack: Array<{ kind: 'media' | 'other'; header: string }> = [];
  let cursor = 0;

  while (cursor < css.length) {
    const open = css.indexOf('{', cursor);
    const close = css.indexOf('}', cursor);
    if (open === -1 && close === -1) break;
    if (close !== -1 && (open === -1 || close < open)) {
      stack.pop();
      cursor = close + 1;
      continue;
    }
    const rawHeader = css.slice(cursor, open).trim();
    const lastSemi = rawHeader.lastIndexOf(';');
    const header = (lastSemi >= 0 ? rawHeader.slice(lastSemi + 1) : rawHeader).trim().replace(/\s+/g, ' ');
    if (header.startsWith('@media')) {
      stack.push({ kind: 'media', header });
      cursor = open + 1;
      continue;
    }
    if (header.startsWith('@')) {
      stack.push({ kind: 'other', header });
      cursor = open + 1;
      continue;
    }
    // Style rule: find its closing brace (no nested style rules in our CSS, except safe skip)
    const media = stack.filter((entry) => entry.kind === 'media').map((entry) => entry.header);
    out.push({ file, selector: header, media });
    stack.push({ kind: 'other', header });
    cursor = open + 1;
  }
  return out;
}

/** True when a selector applies a real `:hover` trigger (not merely `:not(:hover)`). */
function hasActiveHover(selector: string): boolean {
  const cleaned = selector.replace(/:not\([^)]*:hover[^)]*\)/g, '');
  return /:hover\b/.test(cleaned);
}

const FINE_HOVER_QUERY = /\(hover:\s*hover\)\s*and\s*\(pointer:\s*fine\)/;

describe('multi-device hover safety guard', () => {
  const all = COMPONENT_SHEETS.flatMap((file) => scopedRules(file, readSheet(file)));

  it('scans the full stylesheet corpus including feature-local sheets', () => {
    expect(COMPONENT_SHEETS.length).toBeGreaterThan(20);
    expect(all.filter((rule) => hasActiveHover(rule.selector)).length).toBeGreaterThan(40);
  });

  it('flags an unguarded :hover rule so this guard cannot go vacuous', () => {
    const planted = scopedRules('x.css', 'button:hover { color: red; } @media (hover: hover) and (pointer: fine) { a:hover { color: blue; } }');
    const unguarded = planted.filter((r) => hasActiveHover(r.selector) && !r.media.some((m) => FINE_HOVER_QUERY.test(m)));
    expect(unguarded.map((r) => r.selector)).toEqual(['button:hover']);
  });

  it('guards every active :hover rule inside @media (hover: hover) and (pointer: fine)', () => {
    const unguarded = all.filter((rule) => hasActiveHover(rule.selector) && !rule.media.some((m) => FINE_HOVER_QUERY.test(m)));
    expect(
      unguarded.map((r) => `${r.file}: ${r.selector}`),
      'Every :hover rule must sit inside @media (hover: hover) and (pointer: fine) to prevent sticky taps on touch screens',
    ).toEqual([]);
  });
});
