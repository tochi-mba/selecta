import { errorText } from '../errors';
import { useState } from 'react';
import { when } from './adminApi';
import { useLoad } from './parts';
import { ActionButton, REASONS, useConsole, write } from './safety';
import { Problem, Section, words } from './ui';

type Definition = { kind: 'list'; workspace_ids: string[]; unmatched?: number } | { kind: 'filter'; plan?: string; created_after?: number; created_before?: number; hosted?: boolean };
export type Segment = { id: string; name: string; definition: Definition; actor: string; created_at: number; count: number; too_many: boolean };
type DryRun = { segment_id: string; flag_id: string; value: 'on' | 'off' | 'default'; count: number; changing: number; max: number; too_many: boolean; sample: { workspace_id: string; value_now: string }[]; digest: string };

const VALUE_WORDS = { on: 'on', off: 'off', default: 'back to everyone’s' } as const;

/** What a segment holds, in a line. */
export function segmentWords(definition: Definition): string {
  if (definition.kind === 'list') return `A list of ${definition.workspace_ids.length} accounts${definition.unmatched ? ` (${definition.unmatched} named matched no account)` : ''}`;
  const parts = [
    definition.plan ? `on ${words(definition.plan)}` : null,
    definition.created_after ? `joined from ${when(definition.created_after)}` : null,
    definition.created_before ? `joined before ${when(definition.created_before)}` : null,
    definition.hosted === true ? 'with a cloud library' : definition.hosted === false ? 'without a cloud library' : null,
  ].filter(Boolean);
  return `Accounts ${parts.join(', ')}`;
}

const day = (text: string) => (text ? Math.round(new Date(`${text}T00:00:00Z`).getTime() / 1000) : undefined);

/**
 * admin.segments: saved lists and filters of accounts on Customers, and one feature switched for
 * every account in a segment: always a dry run first, then a delayed action quoting it with the
 * count typed (15 minutes, cancellable from Staff and security, Waiting actions).
 */
export function Segments() {
  const ctx = useConsole();
  const list = useLoad(() => ctx.api<{ segments: Segment[]; max: number }>('/admin/segments'), [ctx.api]);
  const [name, setName] = useState('');
  const [kind, setKind] = useState<'list' | 'filter'>('list');
  const [accounts, setAccounts] = useState('');
  const [plan, setPlan] = useState('');
  const [after, setAfter] = useState('');
  const [before, setBefore] = useState('');
  const [hosted, setHosted] = useState('');
  const [chosen, setChosen] = useState('');
  const [flagId, setFlagId] = useState('cloud.hosted_media');
  const [value, setValue] = useState<'on' | 'off' | 'default'>('on');
  const [dry, setDry] = useState<DryRun | null>(null);
  const [error, setError] = useState('');

  const saveSegment = async () => {
    setError('');
    const definition = kind === 'list'
      ? { kind, accounts: accounts.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean) }
      : { kind, plan: plan || undefined, created_after: day(after), created_before: day(before), hosted: hosted === '' ? undefined : hosted === 'yes' };
    try {
      const saved = await write<Segment>(ctx.api, { path: '/admin/segments', body: { name, definition } });
      ctx.toast({ text: `Saved “${saved.name}”: ${saved.count} accounts now.`, tone: 'ok' });
      setName(''); setAccounts('');
      await list.reload();
    } catch (problem) { setError(errorText(problem)); }
  };
  const preview = async () => {
    setError(''); setDry(null);
    try { setDry(await write<DryRun>(ctx.api, { path: `/admin/segments/${chosen}/configure/dry-run`, body: { flag_id: flagId.trim(), value } })); }
    catch (problem) { setError(errorText(problem)); }
  };
  const queue = (run: DryRun) => ctx.ask({
    action: 'segment.configure', title: `Switch ${run.flag_id} ${VALUE_WORDS[run.value]} for ${run.count} accounts`, button: `Queue: ${run.flag_id} for ${run.count} accounts`,
    consequences: [`${run.changing} of ${run.count} accounts change; the rest already have it ${VALUE_WORDS[run.value]}.`, 'It waits 15 minutes and alerts every Owner; it can be cancelled until then.', 'It is one flag rules version, so Flags can roll it back.'],
    confirmText: String(run.count), confirmLabel: `Type ${run.count} to confirm`, reasons: REASONS.support, irreversible: false, delayed: true,
    run: async (reason, confirm) => {
      await write(ctx.api, { path: `/admin/segments/${run.segment_id}/configure`, body: { flag_id: run.flag_id, value: run.value, reason, version: run.digest, read_at: Date.now() / 1000, confirm } });
      ctx.toast({ text: `Queued for 15 minutes: ${run.flag_id} for ${run.count} accounts. Cancel it from Staff and security, Waiting actions.`, tone: 'ok' });
      setDry(null);
    },
    done: 'Queued.',
  });

  if (!ctx.can('accounts.list')) return null;
  const segments = list.data?.segments ?? [];
  return (
    <Section title="Segments" tour="segments" help="Saved lists and filters of accounts. Switch one feature for every account in a segment: always a dry run first, at most 500 a run, and it waits 15 minutes before it runs.">
      <Problem error={list.error || error} />
      <form className="admin-inline-form" aria-label="Save a segment" onSubmit={(event) => { event.preventDefault(); void saveSegment(); }}>
        <label>Name<input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required /></label>
        <label>Kind<select value={kind} onChange={(event) => setKind(event.target.value as 'list' | 'filter')}><option value="list">A list of accounts</option><option value="filter">A filter</option></select></label>
        {kind === 'list'
          ? <label>Emails or workspace ids (one per line or comma separated)<textarea rows={3} value={accounts} onChange={(event) => setAccounts(event.target.value)} /></label>
          : <>
            <label>Plan<select value={plan} onChange={(event) => setPlan(event.target.value)}><option value="">Any plan</option><option value="free">Free</option><option value="standard">Standard</option><option value="premium">Premium</option></select></label>
            <label>Joined from<input type="date" value={after} onChange={(event) => setAfter(event.target.value)} /></label>
            <label>Joined before<input type="date" value={before} onChange={(event) => setBefore(event.target.value)} /></label>
            <label>Cloud library<select value={hosted} onChange={(event) => setHosted(event.target.value)}><option value="">Either</option><option value="yes">Has one</option><option value="no">Has none</option></select></label>
          </>}
        <button type="submit" disabled={!name.trim()}>Save segment</button>
      </form>
      {segments.length === 0 && !list.error && <p className="admin-note">No segment saved yet.</p>}
      {segments.length > 0 && <ul className="admin-health">{segments.map((segment) => (
        <li key={segment.id}><strong>{segment.name}</strong><span>{segmentWords(segment.definition)}: {segment.count}{segment.too_many ? '+' : ''} accounts now</span><small className="admin-soft">saved {when(segment.created_at)}</small></li>
      ))}</ul>}
      {segments.length > 0 && <form className="admin-inline-form" aria-label="Switch a feature for a segment" onSubmit={(event) => { event.preventDefault(); void preview(); }}>
        <label>Segment<select value={chosen} onChange={(event) => { setChosen(event.target.value); setDry(null); }}><option value="">Choose one</option>{segments.map((segment) => <option key={segment.id} value={segment.id}>{segment.name}</option>)}</select></label>
        <label>Feature (flag id)<input value={flagId} onChange={(event) => { setFlagId(event.target.value); setDry(null); }} /></label>
        <label>Switch<select value={value} onChange={(event) => { setValue(event.target.value as 'on' | 'off' | 'default'); setDry(null); }}><option value="on">On</option><option value="off">Off</option><option value="default">Back to everyone’s</option></select></label>
        <button type="submit" disabled={!chosen || !flagId.trim()}>Dry run</button>
      </form>}
      {dry && <div className="admin-dry-run" role="region" aria-label="Dry run">
        <p><strong>{dry.count} accounts</strong> would have {dry.flag_id} {VALUE_WORDS[dry.value]}; {dry.changing} of them change.{dry.too_many && ` That is over the limit of ${dry.max} a run; narrow the segment.`}</p>
        {dry.sample.length > 0 && <ul>{dry.sample.map((row) => <li key={row.workspace_id}><code>{row.workspace_id.slice(0, 13)}</code>: now {row.value_now}</li>)}</ul>}
        {!dry.too_many && dry.count > 0 && <ActionButton permission={dry.flag_id === 'cloud.hosted_media' ? 'accounts.configure' : 'flags.user_override'} onPress={() => queue(dry)}>Queue the switch…</ActionButton>}
      </div>}
    </Section>
  );
}
