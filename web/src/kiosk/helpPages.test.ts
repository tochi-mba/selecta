import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { HELP_PAGES, helpFile, helpPage, markdownToHtml } from '../../helpPages.vite';
import { KIOSK_GUIDE_URL } from '../business/copy/onboarding';
import { GUIDE_URL } from './copy';

// T-20261129-0ba7: the kiosk setup guide is published by the build from its Markdown, and every
// link to a help page names an address the build produces.

const repo = resolve(__dirname, '../../..');

describe('help pages', () => {
  it('the kiosk player and the Pair a player form link to an address the build makes', () => {
    for (const link of [GUIDE_URL, KIOSK_GUIDE_URL]) expect(Object.keys(HELP_PAGES)).toContain(link);
    expect(helpFile('/help/kiosk-setup')).toBe('help/kiosk-setup.html');
  });

  it('makes the guide page from the document itself, in the brand, without internal references', () => {
    const markdown = readFileSync(resolve(repo, HELP_PAGES['/help/kiosk-setup']), 'utf8');
    const page = helpPage(markdown);
    expect(page).toContain('<title>Setting up a SelectaDJ player | SelectaDJ</title>');
    expect(page).toContain('<h2>2. Make it start with sound, without a tap</h2>');
    expect(page).toContain('<th scope="col">Platform</th>');
    expect(page).toContain('<strong>restore on AC power loss</strong>');
    expect(page).not.toMatch(/ADR-\d{4}/);
  });

  it('reads lists with wrapped lines, tables and inline code', () => {
    const html = markdownToHtml('# T\n\n1. One\n   more\n2. `two`\n\n| a | b |\n|---|---|\n| <x> | [y](/z) |\n');
    expect(html).toBe('<h1>T</h1>\n<ol><li>One more</li><li><code>two</code></li></ol>\n<div class="table"><table><thead><tr><th scope="col">a</th><th scope="col">b</th></tr></thead><tbody><tr><td>&lt;x&gt;</td><td><a href="/z">y</a></td></tr></tbody></table></div>');
  });
});
