import { Problem } from './ui';
import { errorText } from '../errors';
import { useMemo, useState } from 'react';
import { AdminError, AdminFetch, pressKey, when } from './adminApi';
import { useLoad } from './parts';

export type AccountFlag = {
  flag_id: string; label: string; area: string; about?: string;
  value: 'on' | 'off' | 'default'; version?: string;
  build_on: boolean; rules_default: boolean; source: string;
  last_change: { version: number; author: string; reason: string; at: number } | null;
};
type Answer = { workspace_id: string; flags: AccountFlag[]; version: string };

const VALUE_WORDS = { on: 'On for this account', off: 'Off for this account', default: 'As everyone else' } as const;

/** Why a flag is what it is for this account, in a line. */
export function flagWhy(flag: AccountFlag): string {
  if (!flag.build_on) return 'Off in this build, so a switch here changes nothing until the build has it.';
  if (flag.value === 'on') return 'On because of a console switch for this account.';
  if (flag.value === 'off') return 'Off because of a console switch for this account.';
  return flag.rules_default ? 'Follows the flag’s own rules and the plan (on unless a rule says otherwise).' : 'Follows the flag’s own rules and the plan (off unless a rule grants it).';
}

/** Group by area, keeping only the flags whose id, label or area match the search. */
export function groupFlags(list: readonly AccountFlag[], search: string): [string, AccountFlag[]][] {
  const needle = search.trim().toLowerCase();
  const groups = new Map<string, AccountFlag[]>();
  for (const flag of list) {
    if (needle && ![flag.flag_id, flag.label, flag.area].some((text) => text.toLowerCase().includes(needle))) continue;
    groups.set(flag.area, [...(groups.get(flag.area) ?? []), flag]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

/**
 * admin.account_switches: every feature that can be switched for one account, on the customer's
 * Configuration tab (GET and PUT /api/admin/customers/{id}/flags). Searchable and grouped by area;
 * each says on, off or as everyone else, and why. A change needs a reason, is Careful (it runs at
 * once and offers Undo), and the server writes it to the audit log as `account.flag`.
 */
export function AccountFlags({ api, userId, canChange, ensureChanges }: { api: AdminFetch; userId: string; canChange: boolean; ensureChanges?: () => Promise<boolean> }) {
  const state = useLoad(() => api<Answer>(`/admin/customers/${userId}/flags`), [api, userId]);
  const [search, setSearch] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [done, setDone] = useState<{ text: string; flag: AccountFlag; before: AccountFlag['value'] } | null>(null);
  const [readAt, setReadAt] = useState(() => Date.now() / 1000);
  const groups = useMemo(() => groupFlags(state.data?.flags ?? [], search), [state.data, search]);

  const change = async (flag: AccountFlag, value: AccountFlag['value'], why: string) => {
    setBusy(flag.flag_id); setError('');
    try {
      const send = () => api<AccountFlag>(`/admin/customers/${userId}/flags/${encodeURIComponent(flag.flag_id)}`, {
        method: 'PUT', body: JSON.stringify({ value, reason: why, version: flag.version, read_at: readAt }),
        headers: { 'Idempotency-Key': pressKey() },
      });
      let saved: AccountFlag;
      try { saved = await send(); }
      catch (problem) {
        if (problem instanceof AdminError && problem.code === 'view_mode' && ensureChanges && await ensureChanges()) saved = await send();
        else throw problem;
      }
      setDone({ text: `${flag.label}: ${VALUE_WORDS[value].toLowerCase()}.`, flag: { ...flag, ...saved }, before: flag.value });
      setReason('');
      await state.reload();
      setReadAt(Date.now() / 1000);
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(null); }
  };

  return (
    <section className="admin-config" aria-label="Features for this account" data-tour="account-flags">
      <h3>Features for this account</h3>
      <Problem error={state.error || error} />
      {!state.data && !state.error && <p className="admin-skeleton" aria-busy="true">Loading this account’s features…</p>}
      {state.data && <>
        <div className="admin-inline-form">
          <label>Find a feature<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name, id or area" /></label>
          {canChange && <label>Reason<input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={2000} placeholder="Why, for the audit log" /></label>}
        </div>
        {!canChange && <p className="admin-note">Switching a feature for one account needs a role with the per-account flag permission, and Make changes.</p>}
        {groups.length === 0 && <p className="admin-note">No feature matches “{search}”.</p>}
        {groups.map(([area, list]) => (
          <details key={area} open={search.trim().length > 0}>
            <summary>{area} ({list.length})</summary>
            <ul className="admin-health">
              {list.map((flag) => (
                <li key={flag.flag_id}>
                  <span><strong>{flag.label}</strong> <code>{flag.flag_id}</code></span>
                  <label>
                    <span className="visually-hidden">{flag.label} for this account</span>
                    <select value={flag.value} disabled={!canChange || !reason.trim() || busy !== null}
                      onChange={(event) => void change(flag, event.target.value as AccountFlag['value'], reason.trim())}>
                      {(Object.keys(VALUE_WORDS) as AccountFlag['value'][]).map((value) => <option key={value} value={value}>{VALUE_WORDS[value]}</option>)}
                    </select>
                  </label>
                  <small className="admin-soft">{flagWhy(flag)}{flag.last_change ? ` Flag last changed ${when(flag.last_change.at)} by ${flag.last_change.author}.` : ''}</small>
                </li>
              ))}
            </ul>
          </details>
        ))}
        {canChange && !reason.trim() && <p className="admin-note">Write a reason first; each switch is kept in the audit log with it.</p>}
        {done && <p role="status" className="admin-result">{done.text}{' '}
          <button type="button" className="quiet" disabled={busy !== null} onClick={() => { const { flag, before } = done; setDone(null); void change(flag, before, 'Undo of the previous change'); }}>Undo</button></p>}
      </>}
    </section>
  );
}
