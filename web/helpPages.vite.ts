// The help pages SelectaDJ links to, published by the web build from their Markdown in docs/, so a
// page can never drift from its document (T-20261129-0ba7). Each is a small static page in the
// brand (the error pages' look, web/public/errors), readable signed out, served at its clean
// address: Cloudflare Pages serves help/kiosk-setup.html at /help/kiosk-setup, and the dev server
// does the same here.

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { Plugin } from 'vite';

/** Every help address the build produces, with its document (relative to the repository). */
export const HELP_PAGES: Record<string, string> = {
  '/help/kiosk-setup': 'docs/business/kiosk-setup-guide.md',
};

const escape = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** Inline Markdown: code, bold, links; internal references to ADRs are left out of a public page. */
function inline(text: string): string {
  const plain = text.replace(/\s*\((?:see )?ADR-\d{4}[^)]*\)/g, '');
  return escape(plain)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_all, words: string, href: string) => (/^(https?:|\/|#)/.test(href) ? `<a href="${href}">${words}</a>` : words));
}

/** The Markdown the guides use: headings, paragraphs, lists (with wrapped lines), tables. */
export function markdownToHtml(markdown: string): string {
  const lines = markdown.replace(/\r\n/g, '\n').split('\n');
  const out: string[] = [];
  let at = 0;
  while (at < lines.length) {
    const line = lines[at];
    if (!line.trim()) { at += 1; continue; }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (heading) {
      const level = heading[1].length;
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      at += 1;
      continue;
    }
    if (line.startsWith('|')) {
      const rows: string[][] = [];
      while (at < lines.length && lines[at].startsWith('|')) {
        const cells = lines[at].trim().replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim());
        if (!cells.every((cell) => /^:?-{3,}:?$/.test(cell))) rows.push(cells);
        at += 1;
      }
      const [head, ...body] = rows;
      out.push(`<div class="table"><table><thead><tr>${head.map((cell) => `<th scope="col">${inline(cell)}</th>`).join('')}</tr></thead><tbody>${body.map((row) => `<tr>${row.map((cell) => `<td>${inline(cell)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
      continue;
    }
    const item = /^(\d+\.|-)\s+(.*)$/;
    if (item.test(line)) {
      const ordered = /^\d+\./.test(line);
      const items: string[] = [];
      while (at < lines.length && (item.test(lines[at]) || (/^\s+\S/.test(lines[at]) && items.length))) {
        const found = item.exec(lines[at]);
        if (found) items.push(found[2]);
        else items[items.length - 1] += ` ${lines[at].trim()}`;
        at += 1;
      }
      const tag = ordered ? 'ol' : 'ul';
      out.push(`<${tag}>${items.map((one) => `<li>${inline(one)}</li>`).join('')}</${tag}>`);
      continue;
    }
    const paragraph: string[] = [];
    while (at < lines.length && lines[at].trim() && !/^(#{1,4}\s|\||\d+\.\s|-\s)/.test(lines[at])) {
      paragraph.push(lines[at].trim());
      at += 1;
    }
    out.push(`<p>${inline(paragraph.join(' '))}</p>`);
  }
  return out.join('\n');
}

const MARK = '<svg width="32" height="32" viewBox="0 0 512 512" aria-hidden="true"><rect width="512" height="512" rx="96" fill="#100f0c"/><circle cx="256" cy="256" r="192" fill="#e8ff3a"/><circle cx="256" cy="256" r="51" fill="#100f0c"/></svg>';

const STYLE = `:root{color-scheme:dark light;--bg:#100f0c;--card:#1a1814;--ink:#f4f0e4;--soft:#a8a292;--line:#3a362c;--lime:#e8ff3a}
@media (prefers-color-scheme:light){:root{--bg:#f5f2e9;--card:#fffdf6;--ink:#16140e;--soft:#5c5749;--line:#d5cfbd}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}
main{max-width:760px;margin:0 auto;padding:24px 16px 48px}
.brand{display:flex;align-items:center;gap:10px;margin:0 0 24px;font-weight:700;font-size:20px;color:inherit;text-decoration:none;font-family:'Space Grotesk',system-ui,sans-serif}
h1,h2,h3{font-family:'Space Grotesk',system-ui,sans-serif;letter-spacing:-.02em;line-height:1.2}
h1{font-size:clamp(1.6rem,5vw,2.2rem);margin:0 0 16px}
h2{font-size:1.3rem;margin:32px 0 8px}
li{margin:4px 0}
code{font-size:.9em;padding:1px 4px;border:1px solid var(--line);border-radius:4px;background:var(--card);overflow-wrap:anywhere}
.table{overflow-x:auto;border:1px solid var(--line);border-radius:8px;background:var(--card)}
table{border-collapse:collapse;width:100%;min-width:560px}
th,td{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid var(--line)}
tr:last-child td{border-bottom:0}
a{color:inherit}
a:focus-visible{outline:2px solid var(--lime);outline-offset:2px}`;

/** The whole page for one document. */
export function helpPage(markdown: string): string {
  const body = markdownToHtml(markdown);
  const title = /^#\s+(.*)$/m.exec(markdown)?.[1] ?? 'Help';
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escape(title)} | SelectaDJ</title><style>${STYLE}</style></head><body><main><a class="brand" href="/">${MARK}SelectaDJ</a>${body}</main></body></html>`;
}

/** The file the build writes for a help address. */
export const helpFile = (path: string) => `${path.replace(/^\//, '')}.html`;

/** Writes each help page into the build, and serves them while developing. `repo`: the repository root. */
export function helpPages(repo: string): Plugin {
  const pageFor = (path: string) => helpPage(readFileSync(resolve(repo, HELP_PAGES[path]), 'utf8'));
  return {
    name: 'selecta-help-pages',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = (req.url ?? '').split('?')[0].replace(/\/$/, '');
        if (!(path in HELP_PAGES)) { next(); return; }
        res.setHeader('content-type', 'text/html; charset=utf-8');
        res.end(pageFor(path));
      });
    },
    generateBundle() {
      for (const path of Object.keys(HELP_PAGES)) {
        this.addWatchFile(resolve(repo, HELP_PAGES[path]));
        this.emitFile({ type: 'asset', fileName: helpFile(path), source: pageFor(path) });
      }
    },
  };
}
