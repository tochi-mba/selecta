// admin.account_limits: the account's own numbers in the units staff type, and a change sent
// with its reason and version.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AccountLimits, fromInput, limitWords, toInput, type Limit } from './AccountLimits';
import type { AdminFetch } from './adminApi';

const storage: Limit = { kind: 'storage_bytes', label: 'Cloud library storage', unit: 'bytes', most: 10 * 1024 ** 4, plan: 5e9, own: null, applies: 5e9, version: 'v1' };

describe('Limits for this account', () => {
  it('turns GB and minutes into what the server keeps', () => {
    expect(fromInput('bytes', 42)).toBe(42e9);
    expect(toInput('bytes', 42e9)).toBe(42);
    expect(fromInput('seconds', 30)).toBe(1800);
    expect(limitWords('seconds', 1800)).toBe('30 min');
    expect(limitWords('files', null)).toBe('no limit (fair use)');
  });

  it('sets a storage limit with a reason and the version it showed', async () => {
    const sent: { path: string; body: Record<string, unknown> }[] = [];
    const api = (async (path: string, init: RequestInit = {}) => {
      if (init.method === 'PUT') sent.push({ path, body: JSON.parse(String(init.body)) });
      return { workspace_id: 'w1', plan: 'free', enabled: true, limits: [storage], history: [] };
    }) as AdminFetch;
    render(<AccountLimits api={api} userId="u1" canChange />);
    fireEvent.change(await screen.findByLabelText('Reason'), { target: { value: 'pilot' } });
    fireEvent.change(screen.getByLabelText('Cloud library storage in GB'), { target: { value: '42' } });
    fireEvent.click(screen.getByRole('button', { name: 'Set' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ path: '/admin/customers/u1/limits/storage_bytes', body: expect.objectContaining({ value: 42e9, reason: 'pilot', version: 'v1' }) });
    expect(await screen.findByRole('status')).toHaveTextContent('Cloud library storage: 42.0 GB for this account.');
  });
});
