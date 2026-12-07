import { errorText } from '../errors';
import { useState } from 'react';
import { AdminError, AdminFetch, pressKey, when } from './adminApi';
import { useLoad } from './parts';
import { Problem, Section } from './ui';

type Change = { id: string; value: string | number | null; reason: string; actor: string; created_at: number };
type PlatformSetting = {
  key: string; label: string; kind: 'text' | 'number'; permission: string; env: string | null; env_set: boolean;
  default: string | number | null; value: string | number | null; applies: string | number | null; source: string;
  version: string; history: Change[];
};
type Answer = { enabled: boolean; settings: PlatformSetting[] };

export const shown = (value: string | number | null | undefined) => value === null || value === undefined ? 'no limit (fair use)' : typeof value === 'number' ? value.toLocaleString() : value;

/**
 * admin.platform_settings: console-wide settings held in the database, on System. Each says its
 * value now, the default, which applies and why, and its last changes with roll back. A change
 * needs a reason and is Careful; the server checks the permission each setting names.
 */
export function PlatformSettings({ api, can, changing, ensureChanges }: { api: AdminFetch; can: (permission: string) => boolean; changing: boolean; ensureChanges?: () => Promise<boolean> }) {
  const state = useLoad(() => api<Answer>('/admin/settings'), [api]);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [said, setSaid] = useState('');

  const send = async (setting: PlatformSetting, path: string, body: Record<string, unknown>, words: string) => {
    setBusy(true); setError(''); setSaid('');
    try {
      const go = () => api<Answer>(path, { method: path.endsWith('/roll-back') ? 'POST' : 'PUT', body: JSON.stringify({ ...body, reason: reason.trim(), version: setting.version, read_at: Date.now() / 1000 }), headers: { 'Idempotency-Key': pressKey() } });
      try { await go(); }
      catch (problem) {
        if (problem instanceof AdminError && problem.code === 'view_mode' && ensureChanges && await ensureChanges()) await go();
        else throw problem;
      }
      setSaid(words); setReason(''); setTyped((all) => ({ ...all, [setting.key]: '' }));
      await state.reload();
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };

  const data = state.data;
  return (
    <Section title="Settings held here" tour="platform-settings" help="Settings staff change without a deploy. A value set here wins over its environment variable; clearing it hands back to the variable, else the code's default. Every change is kept, and any earlier value can be put back.">
      <Problem error={state.error || error} />
      {!data && !state.error && <p className="admin-skeleton" aria-busy="true">Loading settings…</p>}
      {data && <>
        {!data.enabled && <p className="admin-warning" role="note">Settings held here are switched off in this build (admin.platform_settings): the variables and defaults apply.</p>}
        {changing && <div className="admin-inline-form"><label>Reason<input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={2000} placeholder="Why, for the audit log" /></label></div>}
        <ul className="admin-health">
          {data.settings.map((setting) => {
            const mine = changing && can(setting.permission);
            const raw = typed[setting.key] ?? '';
            return (
              <li key={setting.key}>
                <span><strong>{setting.label}</strong>: {shown(setting.applies)} <small className="admin-soft">from {setting.source}{setting.env ? `; ${setting.env} is ${setting.env_set ? 'set' : 'not set'}` : ''}; default {shown(setting.default)}</small></span>
                {mine && <span className="admin-inline-form">
                  <label>New value for {setting.label}<input type={setting.kind === 'number' ? 'number' : 'email'} min={0} value={raw} onChange={(event) => setTyped((all) => ({ ...all, [setting.key]: event.target.value }))} /></label>
                  <button type="button" disabled={busy || !reason.trim() || !raw.trim()} onClick={() => void send(setting, `/admin/settings/${encodeURIComponent(setting.key)}`, { value: setting.kind === 'number' ? Number(raw) : raw.trim() }, `${setting.label} changed.`)}>Save</button>
                  {setting.value !== null && <button type="button" className="quiet" disabled={busy || !reason.trim()} onClick={() => void send(setting, `/admin/settings/${encodeURIComponent(setting.key)}`, { value: null }, `${setting.label} is back to ${setting.env_set ? 'its variable' : 'the default'}.`)}>Use the default</button>}
                </span>}
                {setting.history.length > 0 && <details><summary>Changes to {setting.label} ({setting.history.length})</summary>
                  <ul>{setting.history.map((change, index) => <li key={change.id}>{shown(change.value)}, {when(change.created_at)} by {change.actor} ({change.reason})
                    {mine && index > 0 && <> <button type="button" className="quiet" disabled={busy || !reason.trim()} onClick={() => void send(setting, `/admin/settings/${encodeURIComponent(setting.key)}/roll-back`, { to: change.id }, `${setting.label} is back to ${shown(change.value)}.`)}>Put this back</button></>}</li>)}</ul>
                </details>}
              </li>
            );
          })}
        </ul>
        {changing && !reason.trim() && <p className="admin-note">Write a reason first; each change is kept in the audit log with it.</p>}
        {!changing && <p className="admin-note">Press Make changes to change a setting.</p>}
        {said && <p role="status" className="admin-result">{said}</p>}
      </>}
    </Section>
  );
}
