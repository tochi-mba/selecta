import { Problem } from './ui';
import { errorText } from '../errors';
import { useState } from 'react';
import { AdminError, AdminFetch, bytes, pressKey, when } from './adminApi';
import { useLoad } from './parts';

type Own = { id: string; kind: string; value: number; reason: string; actor: string; created_at: number; ended_at: number | null; ended_by: string | null };
export type Limit = { kind: string; label: string; unit: 'bytes' | 'songs' | 'seconds' | 'files'; most: number; plan: number | null; own: Own | null; applies: number | null; version: string };
type Answer = { workspace_id: string; plan: string; enabled: boolean; limits: Limit[]; history: Own[] };

const GB = 1_000_000_000;

/** A limit's number as staff type it: storage in GB, time in minutes, the rest as counted. */
export function toInput(unit: Limit['unit'], value: number): number {
  if (unit === 'bytes') return Math.round((value / GB) * 100) / 100;
  if (unit === 'seconds') return Math.round(value / 60);
  return value;
}

export function fromInput(unit: Limit['unit'], typed: number): number {
  if (unit === 'bytes') return Math.round(typed * GB);
  if (unit === 'seconds') return Math.round(typed * 60);
  return Math.round(typed);
}

export function limitWords(unit: Limit['unit'], value: number | null): string {
  if (value === null) return 'no limit (fair use)';
  if (unit === 'bytes') return bytes(value);
  if (unit === 'seconds') return `${Math.round(value / 60).toLocaleString()} min`;
  return `${value.toLocaleString()} ${unit}`;
}

const INPUT_UNIT = { bytes: 'GB', seconds: 'minutes', songs: 'songs', files: 'files' } as const;

/**
 * admin.account_limits: one account's own storage and allowances, on the customer's
 * Configuration tab. Each says the plan's number, the account's own if it has one, and what
 * applies now; setting or clearing needs a reason and is Careful (it runs at once, with Undo).
 */
export function AccountLimits({ api, userId, canChange, ensureChanges }: { api: AdminFetch; userId: string; canChange: boolean; ensureChanges?: () => Promise<boolean> }) {
  const state = useLoad(() => api<Answer>(`/admin/customers/${userId}/limits`), [api, userId]);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState<{ text: string; kind: string; before: number | null } | null>(null);

  const send = async (limit: Limit, value: number | null, why: string, version: string) => {
    setBusy(true); setError('');
    try {
      const put = () => api<Answer>(`/admin/customers/${userId}/limits/${encodeURIComponent(limit.kind)}`, {
        method: 'PUT', body: JSON.stringify({ value, reason: why, version, read_at: Date.now() / 1000 }),
        headers: { 'Idempotency-Key': pressKey() },
      });
      try { await put(); }
      catch (problem) {
        if (problem instanceof AdminError && problem.code === 'view_mode' && ensureChanges && await ensureChanges()) await put();
        else throw problem;
      }
      setDone({ text: value === null ? `${limit.label}: back to the plan’s ${limitWords(limit.unit, limit.plan)}.` : `${limit.label}: ${limitWords(limit.unit, value)} for this account.`, kind: limit.kind, before: limit.own?.value ?? null });
      setReason('');
      setTyped((all) => ({ ...all, [limit.kind]: '' }));
      await state.reload();
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };

  const data = state.data;
  return (
    <section className="admin-config" aria-label="This account's own limits" data-tour="account-limits">
      <h3>Limits for this account</h3>
      <Problem error={state.error || error} />
      {!data && !state.error && <p className="admin-skeleton" aria-busy="true">Loading this account’s limits…</p>}
      {data && <>
        <p className="admin-note">Plan: {data.plan}. Lucy’s allowance is set by its own factor below. Lowering storage below what is stored makes uploads read-only; nothing is deleted.</p>
        {canChange && <div className="admin-inline-form"><label>Reason<input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={2000} placeholder="Why, for the audit log" /></label></div>}
        <ul className="admin-health">
          {data.limits.map((limit) => {
            const raw = typed[limit.kind] ?? '';
            const number = Number(raw);
            const valid = raw.trim() !== '' && Number.isFinite(number) && number >= 0 && fromInput(limit.unit, number) <= limit.most;
            return (
              <li key={limit.kind}>
                <span><strong>{limit.label}</strong>: {limitWords(limit.unit, limit.applies)}
                  {' '}<small className="admin-soft">{limit.own ? `own number since ${when(limit.own.created_at)} (${limit.own.reason}); the plan gives ${limitWords(limit.unit, limit.plan)}` : 'from the plan'}</small></span>
                {canChange && <span className="admin-inline-form">
                  <label>{limit.label} in {INPUT_UNIT[limit.unit]}<input type="number" min={0} step="any" value={raw} placeholder={limit.applies === null ? '' : String(toInput(limit.unit, limit.applies))}
                    onChange={(event) => setTyped((all) => ({ ...all, [limit.kind]: event.target.value }))} /></label>
                  <button type="button" disabled={busy || !reason.trim() || !valid} onClick={() => void send(limit, fromInput(limit.unit, number), reason.trim(), limit.version)}>Set</button>
                  {limit.own && <button type="button" className="quiet" disabled={busy || !reason.trim()} onClick={() => void send(limit, null, reason.trim(), limit.version)}>Use the plan’s</button>}
                </span>}
              </li>
            );
          })}
        </ul>
        {!data.enabled && <p className="admin-warning" role="note">Accounts’ own limits are switched off in this build (admin.account_limits), so the plan’s numbers apply.</p>}
        {!canChange && <p className="admin-note">Changing a limit needs the Billing, Admin or Owner role, and Make changes.</p>}
        {done && <p role="status" className="admin-result">{done.text}{' '}
          <button type="button" className="quiet" disabled={busy} onClick={() => {
            const limit = data.limits.find((one) => one.kind === done.kind);
            const before = done.before;
            setDone(null);
            if (limit) void send(limit, before, 'Undo of the previous change', limit.version);
          }}>Undo</button></p>}
        {data.history.length > 0 && <details><summary>Earlier limits ({data.history.length})</summary>
          <ul>{data.history.map((row) => <li key={row.id}>{data.limits.find((one) => one.kind === row.kind)?.label ?? row.kind}: {limitWords(data.limits.find((one) => one.kind === row.kind)?.unit ?? 'files', row.value)}, set {when(row.created_at)} by {row.actor} ({row.reason}){row.ended_at ? `, ended ${when(row.ended_at)}` : ', in use'}</li>)}</ul>
        </details>}
      </>}
    </section>
  );
}
