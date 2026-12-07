import { FormEvent, useState } from 'react';
import { flagOn } from '../flags';
import { useLoad } from './parts';
import { ActionButton, careful, useConsole, write } from './safety';
import { adminPath } from './route';
import { AdminTable, Badge, Section, Time, words } from './ui';

export type Mfa = { factors: number; types: string[] } | { error: string } | null;
export type Member = {
  id: string; user_id: string | null; email: string | null; status: string | null; role: string | null; created_at: number | null;
  selecta_user_id: string | null; roles: string[]; staff: boolean; you: boolean; mfa: Mfa;
};
type Invitation = { id: string; email: string | null; state: string | null; role: string | null; expires_at: number | null; created_at: number | null };
export type StaffOrg =
  | { connected: false; needs: string[]; link: string }
  | { connected: true; organization_id: string; error: string }
  | { connected: true; organization_id: string; error?: undefined; members: Member[]; invitations: Invitation[]; missing: { user_id: string; email: string | null; roles: string[] }[]; no_role: number; mfa: { staff: number; with_factor: number; policy: string } };

/** The WorkOS dashboard steps, said when the console can't do them itself. */
export const MANUAL_STEPS = 'To enter the console they must also be a member of the WorkOS staff organization. That is done in WorkOS, not in this console: WorkOS dashboard, Organizations, the staff organization, Members, Add member, their email. Check there that the organization requires MFA.';

/** One person's MFA, in words: their factors, read live from WorkOS. */
export function mfaWords(mfa: Mfa | undefined): { text: string; tone: 'ok' | 'bad' | 'neutral' } {
  if (!mfa) return { text: 'Not read', tone: 'neutral' };
  if ('error' in mfa) return { text: 'WorkOS did not say', tone: 'neutral' };
  if (!mfa.factors) return { text: 'No second factor', tone: 'bad' };
  return { text: `${mfa.types.map((t) => (t === 'totp' ? 'Authenticator app' : words(t))).join(', ')}${mfa.factors > 1 ? ` (${mfa.factors})` : ''}`, tone: 'ok' };
}

/** The staff organization read once for the page, or null with admin.workos_staff off. */
export function useStaffOrg() {
  const { api } = useConsole();
  const on = flagOn('admin.workos_staff');
  return useLoad(() => (on ? api<StaffOrg>('/admin/staff/workos') : Promise.resolve(null)), [api, on]);
}

/**
 * admin.workos_staff: the WorkOS staff organization on Staff and security, Staff. Members with
 * their roles here and their MFA read live, who is out of step, and open invitations. Adding,
 * removing and inviting are Careful and audited; the organization's MFA policy stays a WorkOS
 * dashboard setting (its API has no call for it).
 */
export function StaffOrganization({ org, onChange }: { org: ReturnType<typeof useStaffOrg>; onChange: () => void }) {
  const ctx = useConsole();
  const [email, setEmail] = useState('');
  const data = org.data;
  const after = () => { void org.reload(); onChange(); };
  const add = (who: { user_id: string; email: string | null }) => careful(ctx, () => write(ctx.api, { path: '/admin/staff/workos/members', body: { user_id: who.user_id, reason: 'Added to the staff organization from the console' } }).then(after), `${who.email ?? 'They'} can enter the console once they sign in again.`);
  const remove = (member: Member) => careful(ctx, () => write(ctx.api, { path: `/admin/staff/workos/members/${encodeURIComponent(member.id)}/remove`, body: { reason: 'Holds no staff role' } }).then(after), `${member.email ?? 'They'} left the staff organization. Adding them again reactivates it.`);
  const invitation = (row: Invitation, verb: 'resend' | 'revoke') => careful(ctx, () => write(ctx.api, { path: `/admin/staff/workos/invitations/${encodeURIComponent(row.id)}/${verb}`, body: { reason: verb === 'resend' ? 'Invitation resent from the console' : 'Invitation no longer needed' } }).then(after), verb === 'resend' ? `Sent again to ${row.email}.` : `The invitation to ${row.email} is revoked.`);
  const invite = async (event: FormEvent) => {
    event.preventDefault();
    const to = email.trim();
    if (await careful(ctx, () => write(ctx.api, { path: '/admin/staff/workos/invitations', body: { email: to, reason: 'Invited to the staff organization from the console' } }).then(after), `WorkOS emailed ${to} an invitation. Give them a role once they have signed in.`)) setEmail('');
  };

  if (!flagOn('admin.workos_staff')) return null;
  return (
    <Section title="WorkOS staff organization" tour="staff-org" help="To enter the console a person needs a staff role here and an active membership of the WorkOS staff organization, whose sign-in policy requires MFA. Giving a role adds them; revoking their last role removes them.">
      {org.error && <p className="admin-error" role="alert">{org.error}</p>}
      {!data && !org.error && <p className="admin-skeleton" aria-busy="true">Reading WorkOS…</p>}
      {data && !data.connected && <>
        <p className="admin-warning" role="note">WorkOS is not connected here: add {data.needs.join(' and ')} to the API service to read and change the staff organization from the console.</p>
        <p className="admin-soft">{MANUAL_STEPS}</p>
      </>}
      {data && data.connected && data.error !== undefined && <>
        <p className="admin-error" role="alert">{data.error} <button type="button" className="quiet" onClick={() => void org.reload()}>Try again</button></p>
        <p className="admin-soft">{MANUAL_STEPS}</p>
      </>}
      {data && data.connected && data.error === undefined && <>
        <p>
          <Badge tone={data.mfa.with_factor === data.mfa.staff ? 'ok' : 'bad'}>{data.mfa.with_factor} of {data.mfa.staff} staff have a second factor</Badge>{' '}
          <small className="admin-soft">The organization’s MFA policy: {data.mfa.policy}</small>
        </p>
        {data.missing.length > 0 && <div role="region" aria-label="Staff outside the organization">
          <p className="admin-warning">{data.missing.length === 1 ? 'One person holds a staff role but is not in the organization, so they can’t enter the console:' : `${data.missing.length} people hold a staff role but are not in the organization, so they can’t enter the console:`}</p>
          <ul className="admin-plain">{data.missing.map((p) => <li key={p.user_id}>{p.email} <small className="admin-soft">{p.roles.map(words).join(', ')}</small> <ActionButton permission="security.roles.assign" onPress={() => void add(p)} label={`Add ${p.email} to the staff organization`}>Add to the organization</ActionButton></li>)}</ul>
        </div>}
        <AdminTable caption="Staff organization members" rows={data.members} rowKey={(m) => m.id} loading={false}
          empty={<p className="admin-note">No one is in the staff organization yet.</p>}
          cols={[
            { key: 'email', label: 'Person', sort: (m) => m.email ?? '', render: (m) => <>{m.email ?? m.user_id}{m.you && <> <Badge>You</Badge></>}</> },
            { key: 'status', label: 'Membership', render: (m) => <Badge tone={m.status === 'active' ? 'ok' : 'neutral'}>{words(m.status ?? 'unknown')}</Badge> },
            { key: 'roles', label: 'Role here', render: (m) => (m.roles.length ? m.roles.map(words).join(', ') : <span className="admin-soft">No staff role</span>) },
            { key: 'mfa', label: 'MFA', render: (m) => { const said = mfaWords(m.mfa); return m.status === 'active' ? <Badge tone={said.tone}>{said.text}</Badge> : <span className="admin-soft">Not a member now</span>; } },
            { key: 'since', label: 'Since', render: (m) => <Time at={m.created_at} /> },
            { key: 'act', label: 'Actions', render: (m) => (m.status === 'active' && !m.staff && !m.you
              ? <ActionButton permission="security.roles.assign" danger onPress={() => void remove(m)} label={`Remove ${m.email} from the staff organization`}>Remove</ActionButton>
              : null) },
          ]} />
        <h3>Invitations</h3>
        {data.invitations.length === 0 ? <p className="admin-note">No open invitations.</p>
          : <ul className="admin-plain">{data.invitations.map((row) => (
            <li key={row.id}>{row.email} <small className="admin-soft">sent <Time at={row.created_at} />, ends <Time at={row.expires_at} /></small>{' '}
              <ActionButton permission="security.roles.assign" onPress={() => void invitation(row, 'resend')} label={`Resend the invitation to ${row.email}`}>Resend</ActionButton>{' '}
              <ActionButton permission="security.roles.assign" danger onPress={() => void invitation(row, 'revoke')} label={`Revoke the invitation to ${row.email}`}>Revoke</ActionButton></li>
          ))}</ul>}
        {ctx.can('security.roles.assign') && <form className="admin-inline-form" aria-label="Invite to the staff organization" onSubmit={(event) => void invite(event)}>
          <label>Invite someone without a SelectaDJ account<input type="email" value={email} onChange={(event) => setEmail(event.target.value)} maxLength={254} required /></label>
          <button type="submit" disabled={!email.trim() || ctx.changesUntil === null}>Send the invitation</button>
        </form>}
      </>}
    </Section>
  );
}

/** System: how many staff have a second factor, read live from WorkOS (admin.workos_staff). */
export function StaffMfaLine() {
  const org = useStaffOrg();
  const data = org.data;
  return (
    <Section title="Staff two-factor sign-in" help="Each staff member’s second factors, read live from WorkOS. The staff organization’s MFA policy is set in the WorkOS dashboard.">
      {org.error && <p className="admin-error" role="alert">{org.error}</p>}
      {!data && !org.error && <p className="admin-skeleton" aria-busy="true">Reading WorkOS…</p>}
      {data && !data.connected && <p className="admin-soft">WorkOS is not connected: add {data.needs.join(' and ')} to read it here.</p>}
      {data && data.connected && data.error !== undefined && <p className="admin-error">{data.error}</p>}
      {data && data.connected && data.error === undefined && <p>
        <Badge tone={data.mfa.with_factor === data.mfa.staff ? 'ok' : 'bad'}>{data.mfa.with_factor} of {data.mfa.staff} staff have a second factor</Badge>
        {data.missing.length > 0 && <> <Badge tone="bad">{data.missing.length} with a role are outside the staff organization</Badge></>}{' '}
        <a href={adminPath('security', ['staff'])}>See each person on Staff</a>
      </p>}
    </Section>
  );
}
