import { errorText } from '../errors';
import { FormEvent, useMemo, useState } from 'react';
import { DataTable } from '../ui/DataTable';
import { DrawnTick, useMotionOn } from '../views/feelPieces';
import { AdminFetch, post, when } from './adminApi';
import { Command, Panel, useLoad } from './parts';
import { FlagSwitch, Problem } from './ui';

type Rule = { kind: string; params: Record<string, unknown>; enabled: boolean };
type Flag = { id: string; area: string; label: string; about: string; core: boolean; targetable: boolean; signed_out?: boolean; build_on: boolean; kind: string; requires: string[]; rules: Rule[] };
type Counts = { total: number; changed: number; turned_on: number; turned_off: number };
type Impact = { accounts: number; flags: Record<string, Counts & { by_plan: Record<string, Counts> }>; dependents: string[]; broad: boolean; rules: Rule[] };
type Outcome = { applied: boolean; version: number | null; action_id: string | null; execute_after: number | null; warnings: string[] };
type Version = { version: number; flag_id: string; change: string; author: string; reason: string; created_at: number; rules: Rule[] };
type Trace = {
  user_id: string;
  plan: string;
  rule_version: number;
  browser_first_experience?: {
    mode: 'local_first' | 'hosted' | 'both' | 'neither';
    local_first_on: boolean;
    local_first_reason: string;
    hosted_media_on: boolean;
    hosted_media_reason: string;
  };
  flags: { flag_id: string; on: boolean; reason: string; free_room?: string; steps: { layer: string; on: boolean | null; reason: string; detail: string }[] }[];
  /** rooms.first_free: the plan has no Rooms but the account's free room grants them */
  free_room?: { state: 'available' | 'in_use' | 'used'; room_id: string | null; ended_at: number | null; words: string } | null;
};

type FlagAction = 'kill_switch' | 'off_for_tier' | 'off_for_users' | 'rollout' | 'schedule';
const ACTIONS: { id: FlagAction; label: string }[] = [
  { id: 'kill_switch', label: 'Off for everyone' },
  { id: 'off_for_tier', label: 'Off for a tier' },
  { id: 'off_for_users', label: 'Off for these users' },
  { id: 'rollout', label: 'Roll out to a share' },
  { id: 'schedule', label: 'Schedule' },
];
const PLANS = ['free', 'standard', 'premium'];
const BROWSER_EXPERIENCE_LABEL: Record<NonNullable<Trace['browser_first_experience']>['mode'], string> = {
  local_first: 'music on their devices',
  hosted: 'music in their cloud library',
  both: 'both, on their devices and in their cloud library',
  neither: 'neither',
};

function describe(rule: Rule) {
  const p = rule.params;
  if (rule.kind === 'kill_switch') return 'Off for everyone';
  if (rule.kind === 'segment') return `${p.on ? 'On' : 'Off'} for ${(p.plans as string[] | undefined)?.join(', ') ?? 'a segment'}`;
  if (rule.kind === 'users') return `${p.on ? 'On' : 'Off'} for ${Array.isArray(p.ids) ? p.ids.length : 0} users`;
  if (rule.kind === 'percentage') return `${p.percent}% rollout${p.plans ? ` of ${(p.plans as string[]).join(', ')}` : ''}`;
  if (rule.kind === 'schedule') return `${p.on === false ? 'Off' : 'On'} ${p.from ? `from ${when(p.from as number)}` : ''} ${p.until ? `until ${when(p.until as number)}` : ''}`.trim();
  if (rule.kind === 'follows') return `${p.on === false ? 'Off' : 'On'} wherever ${String(p.flag)} is on`;
  return rule.kind;
}

/** The page form's values as the API's action parameters. */
export function paramsFor(action: FlagAction, form: { plan: string; users: string; percent: number; from: string; until: string }) {
  if (action === 'off_for_tier') return { plan: form.plan };
  if (action === 'off_for_users') return { user_ids: form.users.split(/[\s,]+/).filter(Boolean) };
  if (action === 'rollout') return { percent: form.percent, plans: form.plan ? [form.plan] : undefined };
  if (action === 'schedule') {
    const at = (text: string) => {
      if (!text) return undefined;
      const ms = new Date(text).getTime();
      return Number.isFinite(ms) ? Math.floor(ms / 1000) : undefined;
    };
    return { from: at(form.from), until: at(form.until), on: true };
  }
  return {};
}

export function FlagsPage({ api, can }: { api: AdminFetch; can: (permission: string) => boolean }) {
  const list = useLoad(() => api<{ flags: Flag[] }>('/admin/flags'), [api]);
  const [picked, setPicked] = useState<string | null>(null);
  const areas = useMemo(() => {
    const out = new Map<string, Flag[]>();
    for (const flag of list.data?.flags ?? []) out.set(flag.area, [...(out.get(flag.area) ?? []), flag]);
    return [...out.entries()];
  }, [list.data]);
  const flag = list.data?.flags.find((f) => f.id === picked) ?? null;
  return (
    <div className="admin-page">
      <Problem error={list.error} />
      {flag && <FlagDetail key={flag.id} api={api} flag={flag} can={can} onChanged={() => void list.reload()} />}
      <Trace api={api} />
      {areas.map(([area, flags]) => (
        <Panel key={area} title={area}>
          <DataTable stacked="auto" caption={`${area} flags`} rows={flags} rowKey={(f) => f.id} onPick={(f) => setPicked(f.id)} pickLabel={(f) => `Open flag ${f.id}`}
            columns={[{ key: 'id', label: 'Flag' }, { key: 'label', label: 'Feature' }, { key: 'build_on', label: 'Build default', render: (f) => f.core ? 'Core' : <><FlagSwitch on={f.build_on} />{f.build_on ? 'On' : 'Off'}</> },
              { key: 'rules', label: 'Rules', render: (f) => f.rules.length ? f.rules.map(describe).join('; ') : 'none' }]} />
        </Panel>
      ))}
    </div>
  );
}

function FlagDetail({ api, flag, can, onChanged }: { api: AdminFetch; flag: Flag; can: (p: string) => boolean; onChanged: () => void }) {
  const [action, setAction] = useState<FlagAction>('kill_switch');
  const [form, setForm] = useState({ plan: 'free', users: '', percent: 10, from: '', until: '' });
  const [impact, setImpact] = useState<Impact | null>(null);
  const [outcome, setOutcome] = useState('');
  const [error, setError] = useState('');
  // A change the server saved is confirmed with a drawn tick beside its words (ADR-0477); a change
  // that waits, or a preview, is not saved yet, so it gets none. Keyed by this count to draw again.
  const [saved, setSaved] = useState(0);
  const [savedNow, setSavedNow] = useState(false);
  const moving = useMotionOn();
  const encodedId = encodeURIComponent(flag.id);
  const history = useLoad(() => api<{ versions: Version[] }>(`/admin/flags/history?flag_id=${encodedId}`), [api, encodedId]);
  const body = (reason = '') => ({ action, reason, params: paramsFor(action, form) });
  const updateForm = (patch: Partial<typeof form>) => {
    setForm((prev) => ({ ...prev, ...patch }));
    // Any rule edit invalidates an earlier impact preview so broad rollouts cannot ship unpreviewed.
    setImpact(null);
  };
  const preview = async (event: FormEvent) => {
    event.preventDefault(); setError(''); setOutcome(''); setSavedNow(false);
    try { setImpact(await api<Impact>(`/admin/flags/${encodedId}/impact`, post(body()))); }
    catch (problem) { setError(errorText(problem)); setImpact(null); }
  };
  const apply = async (reason: string) => {
    const done = await api<Outcome>(`/admin/flags/${encodedId}/change`, post(body(reason)));
    setOutcome(done.applied ? `Saved as version ${done.version}.${done.warnings.length ? ` ${done.warnings.join(' ')}` : ''}`
      : `This is a broad change, so it waits: it runs after ${when(done.execute_after)} unless cancelled (action ${done.action_id?.slice(0, 8)}).`);
    setSavedNow(done.applied); if (done.applied) setSaved((count) => count + 1);
    setImpact(null); await history.reload(); onChanged();
  };
  const rollback = async (version: number, reason: string, before = false) => {
    const done = await api<Outcome>('/admin/flags/rollback', post({ version, reason, before }));
    setOutcome(done.applied ? `${before ? 'Undone' : 'Restored'} as version ${done.version}.` : `The rollback is broad, so it waits until ${when(done.execute_after)}.`);
    setSavedNow(done.applied); if (done.applied) setSaved((count) => count + 1);
    await history.reload(); onChanged();
  };
  const previewSelf = async (on: boolean, reason: string) => { await api(`/admin/flags/${encodedId}/preview`, post({ on, reason })); setOutcome(on ? 'On for your account only.' : 'Your preview is off.'); setSavedNow(false); };
  const canApply = action === 'kill_switch'
    ? can('flags.kill_switch')
    : action === 'off_for_users'
      ? (can('flags.user_override') || can('flags.rules.propose'))
      : can('flags.rules.propose');
  const counts = impact?.flags[flag.id];
  return (
    <Panel title={`${flag.label} (${flag.id})`}>
      <p>{flag.about}</p>
      {flag.signed_out && <p className="admin-note" role="note">Visitors who aren’t signed in meet this on the landing page. There is no account for a rule to match, so only Off for everyone and a schedule with no conditions reach them, within seconds; a rule for accounts, tiers or a percentage reaches signed-in members only.</p>}
      {!flag.targetable ? <p className="admin-note">{flag.core ? 'This is a core feature, so it can’t be targeted.' : 'This flag runs the admin console or staff routes, so it can’t be targeted.'}</p> : <>
        <form className="admin-filters" aria-label="Flag change" onSubmit={(event) => void preview(event)}>
          <label>Action<select value={action} onChange={(event) => { setAction(event.target.value as FlagAction); setImpact(null); }}>
            {ACTIONS.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}</select></label>
          {(action === 'off_for_tier' || action === 'rollout') && <label>Tier<select value={form.plan} onChange={(e) => updateForm({ plan: e.target.value })}>
            {action === 'rollout' && <option value="">every tier</option>}{PLANS.map((p) => <option key={p}>{p}</option>)}</select></label>}
          {action === 'off_for_users' && <label>User ids<input value={form.users} onChange={(e) => updateForm({ users: e.target.value })} placeholder="comma separated" /></label>}
          {action === 'rollout' && <label>Percent<input type="number" min={0} max={100} value={form.percent} onChange={(e) => updateForm({ percent: Number(e.target.value) })} /></label>}
          {action === 'schedule' && <><label>From<input type="datetime-local" value={form.from} onChange={(e) => updateForm({ from: e.target.value })} /></label>
            <label>Until<input type="datetime-local" value={form.until} onChange={(e) => updateForm({ until: e.target.value })} /></label></>}
          <button className="primary">Preview impact</button>
        </form>
        <Problem error={error} />
        {impact && <div className="admin-impact" aria-label="Impact preview">
          <p><strong>{counts?.changed ?? 0}</strong> of {impact.accounts} accounts change ({counts?.turned_off ?? 0} lose it, {counts?.turned_on ?? 0} gain it).</p>
          <DataTable stacked="auto" caption="By plan" rows={Object.entries(counts?.by_plan ?? {})} rowKey={([plan]) => plan}
            columns={[{ key: 'plan', label: 'Plan', render: ([plan]) => plan }, { key: 'changed', label: 'Accounts changing', numeric: true, render: ([, c]) => String(c.changed) }, { key: 'total', label: 'Accounts', numeric: true, render: ([, c]) => String(c.total) }]} />
          {impact.dependents.length > 0 && <p>These follow it, because they need it: {impact.dependents.join(', ')}.</p>}
          {impact.broad && action !== 'kill_switch' && <p className="admin-note">This is a broad change: it will wait 15 minutes before it runs.</p>}
          {action === 'kill_switch' && <p className="admin-note">A kill switch is instant and alerts every Owner.</p>}
          {canApply && <Command danger={action === 'kill_switch'} label={`Apply: ${ACTIONS.find((a) => a.id === action)?.label}`} run={apply} />}
        </div>}
        {can('flags.preview_self') && <div className="admin-actions" aria-label="Preview on my account">
          <Command label="Preview on my account" run={(r) => previewSelf(true, r)} />
          <Command label="End my preview" run={(r) => previewSelf(false, r)} />
        </div>}
      </>}
      {outcome && <p role="status">{moving && savedNow && <DrawnTick key={saved} className="admin-saved-tick" />}{outcome}</p>}
      <h3>History</h3>
      <Problem error={history.error} />
      <DataTable stacked="auto" caption="Rule versions" rows={history.data?.versions ?? []} rowKey={(v) => String(v.version)} empty="No changes yet."
        columns={[{ key: 'version', label: 'Version', numeric: true }, { key: 'change', label: 'Change' }, { key: 'rules', label: 'Rules', render: (v) => v.rules.map(describe).join('; ') || 'none' },
          { key: 'author', label: 'By' }, { key: 'reason', label: 'Why' }, { key: 'created_at', label: 'When', render: (v) => when(v.created_at) },
          { key: 'rollback', label: 'Rollback', render: (v) => can('flags.rules.propose') && v.change !== 'preview_on' && v.change !== 'preview_off' ? <>
            <Command label={`Restore version ${v.version}`} run={(r) => rollback(v.version, r)} />
            <Command label={`Undo version ${v.version}`} run={(r) => rollback(v.version, r, true)} /></> : null }]} />
    </Panel>
  );
}

function Trace({ api }: { api: AdminFetch }) {
  const [userId, setUserId] = useState('');
  const [trace, setTrace] = useState<Trace | null>(null);
  const [error, setError] = useState('');
  const [onlyOff, setOnlyOff] = useState(true);
  const run = async (event: FormEvent) => {
    event.preventDefault(); setError('');
    try { setTrace(await api<Trace>(`/admin/flags/explain/${encodeURIComponent(userId.trim())}`)); }
    catch (problem) { setError(errorText(problem)); setTrace(null); }
  };
  const rows = (trace?.flags ?? []).filter((f) => !onlyOff || !f.on);
  return (
    <Panel title="What does this user see, and why?">
      <form className="admin-filters" aria-label="Decision trace" onSubmit={(event) => void run(event)}>
        <label>User id<input value={userId} onChange={(e) => setUserId(e.target.value)} required /></label>
        <label className="admin-check"><input type="checkbox" checked={onlyOff} onChange={(e) => setOnlyOff(e.target.checked)} /> Only features that are off</label>
        <button className="primary">Explain</button>
      </form>
      <Problem error={error} />
      {trace && <>
        {trace.browser_first_experience && <section className="admin-impact" aria-label="Where this account's music lives">
          <h3>Where their music lives: {BROWSER_EXPERIENCE_LABEL[trace.browser_first_experience.mode]}</h3>
          <p><b>Music on their devices (cloud.local_first):</b> {trace.browser_first_experience.local_first_on ? 'On' : 'Off'}: {trace.browser_first_experience.local_first_reason}</p>
          <p><b>Cloud library (cloud.hosted_media):</b> {trace.browser_first_experience.hosted_media_on ? 'On' : 'Off'}: {trace.browser_first_experience.hosted_media_reason}</p>
        </section>}
        {trace.free_room && <p className="admin-impact" aria-label="Their free room"><b>Rooms from their free room:</b> {trace.free_room.words}</p>}
        <DataTable stacked="auto" caption={`Decisions for ${trace.user_id} on ${trace.plan} (rules version ${trace.rule_version})`} rows={rows} rowKey={(f) => f.flag_id} empty="Every feature is on."
          columns={[{ key: 'flag_id', label: 'Flag' }, { key: 'on', label: 'Decision', render: (f) => f.on ? 'On' : 'Off' }, { key: 'reason', label: 'Reason', render: (f) => f.free_room ? `${f.reason}: free room` : f.reason },
            { key: 'steps', label: 'Each layer', render: (f) => f.steps.map((s) => `${s.layer}: ${s.on === null ? 'n/a' : s.on ? 'yes' : 'no'} (${s.reason})`).join(' · ') }]} />
      </>}
    </Panel>
  );
}
