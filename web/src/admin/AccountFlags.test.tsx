// admin.account_switches: the customer's features, searchable and grouped, each with why; a
// switch sends the flag's version and the reason, and Undo puts the old value back.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AccountFlags, flagWhy, groupFlags, type AccountFlag } from './AccountFlags';
import type { AdminFetch } from './adminApi';

const flag = (over: Partial<AccountFlag>): AccountFlag => ({
  flag_id: 'rooms', label: 'Rooms', area: 'Rooms', value: 'default', version: 'v1', build_on: true, rules_default: true,
  source: 'the flag’s own rules and plan', last_change: null, ...over,
});

function fake(start: AccountFlag[]) {
  let flags = start;
  const calls: { path: string; method?: string; body?: Record<string, unknown> }[] = [];
  const api = (async (path: string, init: RequestInit = {}) => {
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ path, method: init.method, body });
    if (init.method === 'PUT') {
      const id = decodeURIComponent(path.split('/').pop()!);
      flags = flags.map((f) => f.flag_id === id ? { ...f, value: body.value, version: `v-${body.value}` } : f);
      return flags.find((f) => f.flag_id === id);
    }
    return { workspace_id: 'w1', flags, version: 'all' };
  }) as AdminFetch;
  return { api, calls };
}

describe('Features for this account', () => {
  it('says why in a line', () => {
    expect(flagWhy(flag({ build_on: false }))).toMatch(/^Off in this build/);
    expect(flagWhy(flag({ value: 'off' }))).toBe('Off because of a console switch for this account.');
    expect(flagWhy(flag({ rules_default: false }))).toMatch(/off unless a rule grants it/);
  });

  it('groups by area and searches id, label and area', () => {
    const list = [flag({}), flag({ flag_id: 'lucy.actions', label: 'Lucy actions', area: 'Lucy' })];
    expect(groupFlags(list, '').map(([area]) => area)).toEqual(['Lucy', 'Rooms']);
    expect(groupFlags(list, 'lucy.act').map(([area, found]) => [area, found.length])).toEqual([['Lucy', 1]]);
  });

  it('switches one feature with a reason and its version, then undoes it', async () => {
    const { api, calls } = fake([flag({})]);
    render(<AccountFlags api={api} userId="u1" canChange />);
    fireEvent.change(await screen.findByLabelText('Reason'), { target: { value: 'support case' } });
    fireEvent.change(screen.getByLabelText('Find a feature'), { target: { value: 'rooms' } });
    const select = screen.getByRole('combobox', { name: 'Rooms for this account' });
    fireEvent.change(select, { target: { value: 'off' } });
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Rooms: off for this account.'));
    const put = calls.find((call) => call.method === 'PUT')!;
    expect(put.path).toBe('/admin/customers/u1/flags/rooms');
    expect(put.body).toMatchObject({ value: 'off', reason: 'support case', version: 'v1' });
    fireEvent.click(within(screen.getByRole('status')).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(2));
    expect(calls.filter((call) => call.method === 'PUT')[1].body).toMatchObject({ value: 'default', version: 'v-off' });
  });

  it('cannot switch without the permission', async () => {
    const { api } = fake([flag({})]);
    render(<AccountFlags api={api} userId="u1" canChange={false} />);
    fireEvent.change(await screen.findByLabelText('Find a feature'), { target: { value: 'rooms' } });
    expect(screen.getByRole('combobox', { name: 'Rooms for this account' })).toBeDisabled();
  });
});
