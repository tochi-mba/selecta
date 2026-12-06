import { describe, expect, it, vi } from 'vitest';
import { loadSupportEmail, SUPPORT_EMAIL, supportEmail, supportHref } from './support';

describe('admin.platform_settings: the support address', () => {
  it('keeps the built-in address when the service cannot say or says something odd', async () => {
    expect(await loadSupportEmail((async () => { throw new Error('offline'); }) as unknown as typeof fetch)).toBe(SUPPORT_EMAIL);
    expect(await loadSupportEmail((async () => new Response(JSON.stringify({ email: 'nope' }))) as unknown as typeof fetch)).toBe(SUPPORT_EMAIL);
  });

  it('uses the address staff set, in every mailto link', async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ email: 'care@example.test' })));
    expect(await loadSupportEmail(fetcher as unknown as typeof fetch, 'https://api.example.test')).toBe('care@example.test');
    expect(fetcher).toHaveBeenCalledWith('https://api.example.test/api/support-contact');
    expect(supportEmail()).toBe('care@example.test');
    expect(supportHref('Help')).toMatch(/^mailto:care@example\.test\?/);
  });
});
