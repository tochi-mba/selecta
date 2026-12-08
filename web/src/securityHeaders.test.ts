import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import { fs, WEB } from './test/sheets';

/** Gap 7: the site's security headers (web/public/_headers). The report-only policy allows the
 * one inline script in index.html by its hash, so a change to that script must change the hash. */
const headers = fs.readFileSync(`${WEB}public/_headers`, 'utf8');
const policy = headers.match(/Content-Security-Policy-Report-Only: (.+)/)?.[1] ?? '';

describe('security headers', () => {
  it('allows exactly the inline scripts each page has, by hash', () => {
    // any case, any attributes, any spacing before the closing >; a script with src= is not inline
    for (const page of ['index.html', 'guest.html', 'kiosk.html', 'display.html']) {
      const html = fs.readFileSync(`${WEB}${page}`, 'utf8').replace(/\r\n/g, '\n');
      for (const [, body] of html.matchAll(/<script\b(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script\s*>/gi)) {
        const hash = createHash('sha256').update(body).digest('base64');
        expect(policy, `${page} has an inline script whose hash is not in _headers`).toContain(`'sha256-${hash}'`);
      }
    }
  });

  it('reports what it would block to the API on both hosts (T-20261124-7d84)', () => {
    // one _headers serves staging and production; each API counts only its own site's reports
    expect(policy).toMatch(/; report-uri https:\/\/api\.selectadj\.app\/api\/csp-report https:\/\/api\.staging\.selectadj\.app\/api\/csp-report\s*$/);
  });

  it('keeps the enforced basics and sends HSTS and a permissions policy', () => {
    expect(headers).toMatch(/^ {2}Content-Security-Policy: frame-ancestors 'none'; object-src 'none'; base-uri 'self'$/m);
    for (const part of ["default-src 'self'", 'connect-src', 'media-src', 'blob:', 'worker-src', "frame-ancestors 'none'"]) expect(policy).toContain(part);
    expect(policy).not.toContain("'unsafe-eval'");
    expect(headers).toMatch(/Strict-Transport-Security: max-age=\d{8,}/);
    // the microphone is ours alone (Lucy's voice input and the DJ Booth); the camera stays off
    expect(headers).toMatch(/Permissions-Policy: .*camera=\(\).*microphone=\(self\)/);
    expect(headers).not.toMatch(/microphone=\*|microphone=\(\*\)/);
  });
});
