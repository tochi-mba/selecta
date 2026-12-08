import { countOf } from '../ui/format';
import { errorText } from '../errors';
import { ReactNode, useCallback, useEffect, useId, useRef, useState } from 'react';
import { below } from '../styles/breakpoints';
import { useMediaQuery } from '../ui/useMediaQuery';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { Meter } from '../ui/Meter';
import { RollingCount, useFeelOn } from '../views/feelPieces';
import { AdminError, bytes } from './adminApi';
import { Workers } from './JobsPage';
import { adminPath, go } from './route';
import { useConsole } from './safety';
import { AdminTable, Badge, Empty, FlagSwitch, Problem, Section, Skeleton, Time, WhatsThis } from './ui';
import { Autoscaler, BudgetForm, ExpireQueued, Fail, failed, Pool, PoolActions, poolName, RetryFailed, waited } from './WorkersActions';

// The Workers page (doc 07b §7B.4, Workers): hosted processing at a glance. One read every 30
// seconds while the tab is open (`useVisiblePoll`); when a read fails the last good numbers stay,
// marked with their time. Each section can fail on its own and says so; the rest stays current.

type RefusedBuild = { pool?: string; worker_build?: string; gateway_build?: string; at: number };
type Gateway = { configured: boolean; setting: string; workers_last_seen: number | null; state: string; detail: string; checked_at?: number; refused_builds?: RefusedBuild[] };
type Collector = { ran: boolean; at?: number; dry_run?: boolean; deleted?: number; deleted_bytes?: number; playback_expired?: number; playback_bytes?: number; failed?: number; kept_unknown?: number };
type AlertMail = { configured: boolean | null; setting: string };
type Storage = { state: 'ok' | 'local' | 'problem' | 'not_configured'; problems: string[]; how?: string };
type Flag = { id: string; about: string; on: boolean; note: string | null };
type Waiting = { workspace_id: string; jobs: number; waiting_since: number | null; user_id: string | null; email: string | null };
type Customers = { hosted_accounts: number; accounts_waiting: number; songs_waiting: number; longest_s: number | null; top: Waiting[]; can_open: boolean };
type PoolCost = { pool: string; rate_per_hour: number | null; seconds_today: number; seconds_month: number; usd_today: number | null; usd_month: number | null };
type Cost = {
  pools: PoolCost[]; usd_today: number; usd_month: number; projected_usd: number; as_of: number; month: string;
  budget: { monthly_usd: number | null; warn_percent: number; status: 'unset' | 'ok' | 'near' | 'projected_over' | 'over'; set_at: number | null; version: string };
};
type StuckAlert = { id: string; created_at: number; summary: string; pool: string | null; acknowledged_at: number | null };
type Status = {
  now: number; pools: Pool[] | Fail; stuck_alerts?: StuckAlert[] | Fail; customers: Customers | Fail; cost: Cost | Fail;
  pieces: { gateway: Gateway | Fail; autoscaler: Autoscaler | Fail; storage: Storage | Fail; flags: Flag[] | Fail; collector?: Collector | Fail; alert_mail?: AlertMail | Fail };
};

const usd = (value: number | null | undefined) => value === null || value === undefined ? 'no rate' : `$${value.toFixed(value < 10 ? 2 : 0)}`;
const hours = (seconds: number) => seconds < 3600 ? `${Math.round(seconds / 60)} min` : `${(seconds / 3600).toFixed(1)} h`;

export function WorkersPage() {
  const { api, can } = useConsole();
  const narrow = useMediaQuery(below('phone'));
  const [data, setData] = useState<Status | null>(null);
  const [readAt, setReadAt] = useState<number | null>(null);
  const [error, setError] = useState('');
  const latest = useRef(0);
  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const next = await api<Status>('/admin/hosted/status');
      if (mine !== latest.current) return;
      setData(next); setReadAt(Date.now() / 1000); setError('');
    } catch (problem) {
      if (mine === latest.current) setError(problem instanceof AdminError ? problem.message : errorText(problem));
    }
  }, [api]);
  useEffect(() => { void load(); }, [load]);
  useVisiblePoll(load, 30_000);
  if (!data) return error ? <Problem error={error} onRetry={() => void load()} /> : <Skeleton rows={8} label="Loading the cloud studio" />;
  const pools = failed(data.pools) ? null : data.pools;
  const auto = failed(data.pieces.autoscaler) ? null : data.pieces.autoscaler;
  const paused = (pools ?? []).filter((p) => p.paused);
  // At phone width the verdicts come first: each pool is a row that opens, and Around the
  // workers moves above the pools so every state is on the first screen. Desktop is unchanged.
  const pieces = <Pieces pieces={data.pieces} narrow={narrow} />;
  return (
    <div className="admin-page">
      <Headline pools={data.pools} />
      <p className="admin-soft admin-asof" role="status">
        {error ? <><Badge tone="warn">Stale</Badge> As of <Time at={readAt} />. The last read failed: {error} <button type="button" className="quiet" onClick={() => void load()}>Try again</button></>
          : <>Checked <Time at={readAt} />; reads again every 30 seconds.</>}
      </p>
      {paused.map((p) => (
        <p key={p.pool} className="admin-pause-banner" role="status">
          <strong>{poolName(p.pool)} is paused</strong>{p.paused?.target === '*' ? ' (every pool, from Emergency)' : ''}{p.paused?.since && <> since <Time at={p.paused.since} /></>}: {p.paused?.reason || 'no reason given'}. Workers claim nothing new from it; running work finishes. {p.queued > 0 && `${p.queued} jobs wait meanwhile.`}
        </p>
      ))}
      <StuckAlerts alerts={data.stuck_alerts} />
      {narrow && pieces}
      <Section title="Pools" tour="workers-pools" help={POOL_HELP}>
        {failed(data.pools) ? <Problem error={data.pools.error} onRetry={() => void load()} />
          : <ul className="admin-pools">{data.pools.map((pool) => narrow
            ? <PoolRow key={pool.pool} pool={pool} autoscaler={auto} onChange={() => void load()} />
            : <PoolCard key={pool.pool} pool={pool} autoscaler={auto} onChange={() => void load()} />)}</ul>}
      </Section>
      {!narrow && pieces}
      <CustomersSection customers={data.customers} />
      <CostSection cost={data.cost} onChange={() => void load()} narrow={narrow} />
      {(can('jobs.retry') || can('jobs.cancel')) && (
        <Section title="Many jobs at once" tour="workers-bulk" help="Each counts first and says how many jobs and accounts it would touch. Retry runs at once; cancelling waits 15 minutes and can be cancelled.">
          <div className="admin-bulks">
            <RetryFailed onChange={() => void load()} />
            <ExpireQueued pools={(pools ?? []).map((p) => p.pool)} onChange={() => void load()} />
          </div>
        </Section>
      )}
      {can('workers.read') && <Workers api={api} canDrain={can('workers.drain')} />}
      <Explainer />
    </div>
  );
}

/** The jobs side's stuck-queue alerts (queue_watch, once per pool an hour); also in Alerts. */
function StuckAlerts({ alerts }: { alerts?: StuckAlert[] | Fail }) {
  if (!alerts) return null;
  if (failed(alerts)) return <Problem error={alerts.error} />;
  const open = alerts.filter((a) => !a.acknowledged_at);
  if (!open.length) return null;
  const link = adminPath('security', ['alerts']);
  return (
    <Section title="Stuck-queue alerts, last 24 hours" tour="workers-alerts" help="Raised by the maintenance service when a pool’s oldest queued job has waited over 15 minutes, at most once per pool an hour. Nothing is ever cancelled automatically. Acknowledge them in Staff and security, Alerts."
      actions={<a href={link} onClick={(event) => { event.preventDefault(); go(link); }}>Open Alerts</a>}>
      <ul className="admin-list">{open.slice(0, 5).map((a) => <li key={a.id} data-lift="row"><Time at={a.created_at} /> {a.summary} <Badge tone="warn">New</Badge></li>)}</ul>
    </Section>
  );
}

function Headline({ pools }: { pools: Pool[] | Fail }) {
  if (failed(pools)) return <p className="admin-headline problem" data-tour="workers-headline" role="status">The pool numbers couldn’t be read. The rest of the page is current.</p>;
  const worst = (state: string) => pools.filter((p) => p.verdict.state === state);
  const never = pools.every((p) => p.last_heartbeat === null);
  const queued = pools.reduce((n, p) => n + p.queued, 0);
  let level: 'ok' | 'partial' | 'problem' = 'ok';
  let text: string;
  const problems: string[] = [];
  if (worst('waiting').length) {
    const p = worst('waiting')[0];
    problems.push(`${worst('waiting').map((x) => poolName(x.pool)).join(' and ')}: waiting for a worker. ${p.queued} jobs queued, the oldest for ${waited(p.oldest_wait_s)}, and no worker is taking them.`);
  }
  if (worst('failing').length) problems.push(`${worst('failing').map((p) => poolName(p.pool)).join(' and ')}: failing; the latest attempts all failed.`);
  if (problems.length) {
    level = 'problem';
    text = problems.join(' ');
  } else if (never) {
    level = 'partial';
    text = queued ? `No worker has ever checked in, and ${queued} jobs are waiting.` : 'No worker has ever checked in. Nothing is waiting yet.';
  } else if (worst('paused').length) {
    level = 'partial';
    text = `${worst('paused').map((p) => poolName(p.pool)).join(' and ')} paused by staff; the other pools are fine.`;
  } else if (worst('working').length) {
    text = 'The cloud studio is working.';
  } else {
    text = 'Every pool is idle: nothing is waiting.';
  }
  return <p className={`admin-headline ${level}`} data-tour="workers-headline" role="status">{text}</p>;
}

function Fig({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

// One explanation for every figure of a pool, on the Pools section's "?", as Overview explains
// its Services list once rather than on each line (the cards repeat the same eight figures).
const POOL_HELP = 'One worker pool per kind of work; each card says in one word whether it is fine. Workers seen: workers that checked in with the gateway in the last three minutes. Last heartbeat: when any worker of the pool last checked in. Slots in use: jobs being worked on now, of the slots those workers offer. Queued: jobs waiting for a worker, including retries waiting for their time. Running: jobs a worker holds now. Failed, 24 h: jobs that ran out of attempts in the last day (open Jobs to read why). Oldest wait: how long the oldest queued job has waited, and its type; over 15 minutes counts as stuck and raises an alert once an hour. Autoscaler asks for: how many workers the autoscaler last set the pool to.';

const VERDICT_TONE = { working: 'ok', idle: 'neutral', waiting: 'bad', failing: 'bad', paused: 'warn' } as const;

type PoolProps = { pool: Pool; autoscaler: Autoscaler | null; onChange: () => void };

function PoolCard(props: PoolProps) {
  const { pool } = props;
  return (
    <li className={`admin-pool ${pool.verdict.state}`} data-lift="row">
      <div className="admin-pool-head">
        <h3>{poolName(pool.pool)} <code className="admin-soft">{pool.pool}</code></h3>
        <Badge tone={VERDICT_TONE[pool.verdict.state]}>{pool.verdict.label}</Badge>
      </div>
      <PoolBody {...props} />
    </li>
  );
}

/** At phone width a pool is one row (name, verdict, queued, oldest wait) that opens to the full
 * card; a pool that needs attention starts open. */
function PoolRow(props: PoolProps) {
  const { pool } = props;
  const [open, setOpen] = useState(pool.verdict.state !== 'idle' && pool.verdict.state !== 'working');
  const id = useId();
  return (
    <li className={`admin-pool ${pool.verdict.state}`} data-lift="row">
      <button type="button" className="admin-disclosure" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <strong>{poolName(pool.pool)}</strong>
        <Badge tone={VERDICT_TONE[pool.verdict.state]}>{pool.verdict.label}</Badge>
        <span className="admin-soft">{pool.queued.toLocaleString()} queued, {pool.oldest_wait_s === null ? 'none waiting' : `oldest ${waited(pool.oldest_wait_s)}`}</span>
      </button>
      {open && <div id={id} className="admin-disclosure-body"><PoolBody {...props} /></div>}
    </li>
  );
}

function PoolBody({ pool, autoscaler, onChange }: PoolProps) {
  const size = pool.autoscale_size;
  return (
    <>
      <p className="admin-soft">Runs {pool.does}.</p>
      <p>{pool.verdict.why}</p>
      <dl className="admin-numbers">
        <Fig label="Workers seen"><RollingCount value={pool.workers_seen} format={(n) => n.toLocaleString()} /></Fig>
        <Fig label="Last heartbeat"><Time at={pool.last_heartbeat} /></Fig>
        <Fig label="Slots in use">{pool.slots_in_use} of {pool.slots}<SlotsBar pool={pool} /></Fig>
        <Fig label="Queued"><RollingCount value={pool.queued} format={(n) => n.toLocaleString()} /></Fig>
        <Fig label="Running"><RollingCount value={pool.running} format={(n) => n.toLocaleString()} /></Fig>
        <Fig label="Failed, 24 h">
          <span className={pool.failed_24h ? 'admin-tone-bad' : undefined}>{pool.failed_24h.toLocaleString()}</span>
          {pool.failed_24h > 0 && <> <a href={adminPath('jobs')} onClick={(event) => { event.preventDefault(); go(adminPath('jobs')); }}>Open Jobs</a></>}
        </Fig>
        <Fig label="Oldest wait"><span className={pool.stuck ? 'admin-tone-bad' : pool.oldest_wait_s && pool.oldest_wait_s > 600 ? 'admin-tone-warn' : undefined}>{waited(pool.oldest_wait_s)}</span>{pool.oldest_job_type && <small className="admin-soft"> {pool.oldest_job_type}</small>}</Fig>
        <Fig label="Autoscaler asks for">{size.state === 'unknown' ? <span className="admin-soft">not running</span> : countOf(size.value ?? 0, 'worker')}</Fig>
      </dl>
      {!!pool.retry_overdue && <p className="admin-warning">{pool.retry_overdue} retries are overdue: maintenance (selecta maintain) isn’t putting them back in line.</p>}
      {pool.recent.length > 0 && <p className="admin-soft">Last attempts: {pool.recent.map((a) => a.outcome === 'succeeded' ? 'ok' : (a.error_class ?? a.outcome)).join(', ')}.</p>}
      <PoolActions pool={pool} autoscaler={autoscaler} onChange={onChange} />
    </>
  );
}

/** How full a pool's slots are, as a bar under its words, with the feel on (ADR-0477 plan 3.14).
 * It is the same number from the same 30-second read, so it moves only when the work really
 * changes; the shared Meter eases the fill. With the feel off nothing is drawn, as before. */
function SlotsBar({ pool }: { pool: Pool }) {
  const feel = useFeelOn();
  if (!feel || pool.slots <= 0) return null;
  return <Meter kind="meter" className="admin-slots-meter" label="Slots in use" showLabel={false} value={pool.slots_in_use} max={pool.slots}
    valueText={`${pool.slots_in_use} of ${pool.slots}`} warnAt={0.9} />;
}

type Piece = { name: string; badge: ReactNode; means: ReactNode; todo: ReactNode; extra?: ReactNode };

function gatewayPiece(g: Gateway): Piece {
  const last = g.workers_last_seen ? <>Workers last reached it <Time at={g.workers_last_seen} />.</> : 'No worker has ever reached it.';
  const byState: Record<string, [ReactNode, ReactNode, ReactNode]> = {
    ok: [<Badge tone="ok">Ready</Badge>, <>Workers can register, claim jobs and fetch songs through it, and its database schema matches the API’s. {last}</>, 'Nothing.'],
    not_configured: [<Badge>Not checked</Badge>, <>The API doesn’t know the gateway’s address, so it can’t ask it. {last}</>, <>Set <code>{g.setting}</code> on the API service to the gateway’s public address (the value the workers use), then redeploy.</>],
    unreachable: [<Badge tone="bad">Not answering</Badge>, <>Workers can’t register or claim jobs, so every job waits. {last}</>, 'Open the worker-gateway service in Render: check it is deployed and running, then read its logs.'],
    not_ready: [<Badge tone="bad">Not ready</Badge>, <>It answers, but its database can’t be reached or its migrations are behind. {last}</>, <>Check <code>SELECTA_GATEWAY_DATABASE_URL</code> on the gateway and run <code>selecta db upgrade</code>.</>],
    schema_mismatch: [<Badge tone="bad">Different schema</Badge>, <>The gateway and the API run different deploys, so claims and completions can fail. {last}</>, 'Deploy the same commit to the API and the gateway.'],
  };
  const [badge, means, todo] = byState[g.state] ?? byState.unreachable;
  const refused = g.refused_builds ?? [];
  return { name: 'Worker gateway', badge, means, todo, extra: <>
    {g.configured && <small className="admin-soft">{g.detail}{g.checked_at && <> Checked <Time at={g.checked_at} />.</>}</small>}
    {refused.length > 0 && <div className="admin-warning" role="status">
      <p>In the last hour the gateway turned away {refused.length === 1 ? 'a worker' : `${refused.length} workers`} on another engine build. Each exits and its pool starts it again on the deployed image. <span className="admin-soft">What to do: </span>if this repeats, deploy the workers (<code>modal deploy</code>) from the same commit as the gateway.</p>
      <ul>{refused.map((r, i) => <li key={`${r.at}-${i}`}>{poolName(r.pool ?? 'unknown')}: worker build <code>{r.worker_build ?? 'unknown'}</code>, gateway build <code>{r.gateway_build ?? 'unknown'}</code>, <Time at={r.at} /></li>)}</ul>
    </div>}
  </> };
}

/** The derived-files collector (`storage.derived_gc`): its last run, from the maintenance service. */
export function collectorPiece(c: Collector): Piece {
  const name = 'Derived-files collector';
  if (!c.ran) return { name, badge: <Badge>Not run yet</Badge>, means: 'The maintenance service has not reported a run, so no leftover analysis or playback files have been cleared.', todo: <>Check <code>selecta maintain</code> is running; the collector runs every hour.</> };
  const counts = `${c.deleted ?? 0} leftover files (${bytes(c.deleted_bytes ?? 0)}) and ${c.playback_expired ?? 0} idle playback files (${bytes(c.playback_bytes ?? 0)})`;
  const failedNote = (c.failed ?? 0) > 0 ? ` ${c.failed} could not be removed and are tried again next run.` : '';
  const unknown = (c.kept_unknown ?? 0) > 0 ? ` ${c.kept_unknown} files in folders it does not know were kept.` : '';
  if (c.dry_run) return { name, badge: <Badge tone="warn">Counting only</Badge>, means: <>Last run <Time at={c.at ?? null} />: it would have removed {counts}.{failedNote}{unknown} Nothing was removed, because <code>cloud.derived_gc</code> is off.</>, todo: 'Nothing, unless storage grows: then switch cloud.derived_gc on in Flags.' };
  return { name, badge: <Badge tone={(c.failed ?? 0) > 0 ? 'warn' : 'ok'}>Ran</Badge>, means: <>Last run <Time at={c.at ?? null} />: removed {counts}.{failedNote}{unknown}</>, todo: (c.failed ?? 0) > 0 ? 'If the same files keep failing, read the maintenance service’s logs for the collector.' : 'Nothing.' };
}

/** Whether operator alerts reach a person by email (`notify.operator_alerts`). */
export function alertMailPiece(m: AlertMail): Piece {
  const name = 'Alert mail';
  if (m.configured === null) return { name, badge: <Badge>Not reported</Badge>, means: 'The maintenance service has not said whether alert mail is set up, so a stuck queue may reach nobody.', todo: <>Check <code>selecta maintain</code> is running, then set <code>{m.setting}</code> on it.</> };
  if (m.configured) return { name, badge: <Badge tone="ok">Set up</Badge>, means: 'Operator alerts (a stuck queue, a worker build turned away) are emailed as well as shown here.', todo: 'Nothing.' };
  return { name, badge: <Badge tone="warn">Not set up</Badge>, means: 'Operator alerts only show in this console; nobody is emailed when a queue gets stuck.', todo: <>Set <code>{m.setting}</code> on the maintenance service to the address that should hear about alerts.</> };
}

function autoscalerPiece(a: Autoscaler): Piece {
  const token = <small className="admin-soft">Modal token on this API service: {a.token_on_api ? 'yes' : 'no'} (the autoscaler itself runs on the maintenance service; the value is never shown).</small>;
  if (a.running && a.healthy) return { name: 'Autoscaler', badge: <Badge tone="ok">Running</Badge>, means: <>It starts and stops Modal workers as work arrives. Last pass <Time at={a.last_tick.as_of} />.</>, todo: 'Nothing.', extra: token };
  if (a.running) return { name: 'Autoscaler', badge: <Badge tone="bad">Modal refused</Badge>, means: <>Its last pass (<Time at={a.last_tick.as_of} />) couldn’t scale a pool on Modal.</>, todo: 'Read the maintenance service’s logs for “Couldn’t scale the … pool” and check the Modal app is deployed.', extra: token };
  return {
    name: 'Autoscaler', badge: <Badge tone="warn">Not running</Badge>,
    means: 'Nothing starts workers: every Modal function is set to zero containers, so queued jobs wait until someone starts one by hand.',
    todo: <>Set {a.settings.map((s, i) => <span key={s}>{i ? ', ' : ''}<code>{s}</code></span>)} on the maintenance service (<code>selecta maintain</code>) and keep the <code>cloud.autoscale</code> flag on (launch-operator-checklist, section 5).</>,
    extra: token,
  };
}

function storagePiece(s: Storage): Piece {
  const link = <a href={adminPath('system')} onClick={(event) => { event.preventDefault(); go(adminPath('system')); }}>Open System</a>;
  if (s.state === 'ok') return { name: 'Object storage', badge: <Badge tone="ok">Reachable</Badge>, means: 'Every bucket exists and the API can write to it, so uploads, analysis files and exports can be stored.', todo: 'Nothing.' };
  if (s.state === 'local') return { name: 'Object storage', badge: <Badge>Local disk</Badge>, means: s.how ?? 'The local stack keeps files on disk.', todo: 'Nothing on a local stack.' };
  if (s.state === 'not_configured') return { name: 'Object storage', badge: <Badge tone="bad">Not configured</Badge>, means: 'Nothing can be uploaded or stored, so workers have nothing to work on.', todo: <>{s.how} {link}</> };
  return { name: 'Object storage', badge: <Badge tone="bad">Problem</Badge>, means: s.problems.join(' '), todo: <>Fix the bucket named. {link}</> };
}

/** One line of Around the workers that opens to what it means and what to do (phone width). */
function Disclosure({ name, badge, children }: { name: string; badge: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <li data-lift="row">
      <button type="button" className="admin-disclosure" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}><strong>{name}</strong>{badge}</button>
      {open && <div id={id} className="admin-disclosure-body">{children}</div>}
    </li>
  );
}

function Pieces({ pieces, narrow }: { pieces: Status['pieces']; narrow: boolean }) {
  const list: (Piece | { name: string; error: string })[] = [
    failed(pieces.gateway) ? { name: 'Worker gateway', error: pieces.gateway.error } : gatewayPiece(pieces.gateway),
    failed(pieces.autoscaler) ? { name: 'Autoscaler', error: pieces.autoscaler.error } : autoscalerPiece(pieces.autoscaler),
    failed(pieces.storage) ? { name: 'Object storage', error: pieces.storage.error } : storagePiece(pieces.storage),
    ...(pieces.collector ? [failed(pieces.collector) ? { name: 'Derived-files collector', error: pieces.collector.error } : collectorPiece(pieces.collector)] : []),
    ...(pieces.alert_mail ? [failed(pieces.alert_mail) ? { name: 'Alert mail', error: pieces.alert_mail.error } : alertMailPiece(pieces.alert_mail)] : []),
  ];
  return (
    <Section title="Around the workers" tour="workers-pieces" help="What workers need to process anything. Each line says what its state means and what to do about it.">
      <ul className="admin-pieces">{list.map((piece) => 'error' in piece
        ? <li key={piece.name} data-lift="row"><strong>{piece.name}</strong><Problem error={piece.error} /></li>
        : narrow ? <Disclosure key={piece.name} name={piece.name} badge={piece.badge}>
          <p><span className="admin-soft">What this means: </span>{piece.means}</p>
          <p><span className="admin-soft">What to do: </span>{piece.todo}</p>
          {piece.extra}
        </Disclosure>
        : <li key={piece.name} data-lift="row">
          <div className="admin-pool-head"><strong>{piece.name}</strong>{piece.badge}</div>
          <p><span className="admin-soft">What this means: </span>{piece.means}</p>
          <p><span className="admin-soft">What to do: </span>{piece.todo}</p>
          {piece.extra}
        </li>)}
        {narrow && !failed(pieces.flags)
          ? <Disclosure name="Cloud studio flags" badge={<Badge tone={pieces.flags.every((f) => f.on) ? 'ok' : 'warn'}>{pieces.flags.filter((f) => f.on).length} of {pieces.flags.length} on</Badge>}><Flags flags={pieces.flags} /></Disclosure>
          : <li data-lift="row"><strong>Cloud studio flags</strong>{failed(pieces.flags) ? <Problem error={pieces.flags.error} /> : <Flags flags={pieces.flags} />}</li>}
      </ul>
    </Section>
  );
}

function Flags({ flags }: { flags: Flag[] }) {
  return <>
    <ul className="admin-health">{flags.map((f) => (
      <li key={f.id}><code>{f.id}</code><FlagSwitch on={f.on} /><Badge tone={f.on ? 'ok' : 'warn'}>{f.on ? 'On' : 'Off'}</Badge><span>{f.about}{f.note && `. ${f.note}`}.</span></li>
    ))}</ul>
    <p><span className="admin-soft">What to do: </span>a flag that is off here is off in the build; change it in Flags, or grant a cloud library to an account from its customer page.</p>
  </>;
}

function CustomersSection({ customers }: { customers: Customers | Fail }) {
  return (
    <Section title="What customers see meanwhile" tour="workers-customers" help="Accounts with a cloud library and how long their songs have waited for processing. Their song card says “waiting for a worker” while nothing takes their jobs.">
      {failed(customers) ? <Problem error={customers.error} /> : <>
        <div className="admin-kpis">
          <Kpi label="Accounts with a cloud library" help="Accounts granted cloud library storage and processing (cloud.hosted_media) from their customer page." value={customers.hosted_accounts} />
          <Kpi label="Accounts waiting" help="Accounts with cloud studio work queued or running now." value={customers.accounts_waiting} tone={customers.accounts_waiting ? 'warn' : undefined} />
          <Kpi label="Songs waiting for analysis" help="Song analyses not finished yet. A song can’t join a server mix until it is analysed." value={customers.songs_waiting} />
          <div className="admin-kpi"><span className="admin-kpi-label">Longest wait<WhatsThis label="Longest wait">The longest any account’s oldest unfinished job has waited.</WhatsThis></span><strong className={customers.longest_s && customers.longest_s > 3600 ? 'admin-tone-bad' : undefined}>{customers.longest_s ? waited(customers.longest_s) : 'none'}</strong></div>
        </div>
        {customers.hosted_accounts === 0 && customers.top.length === 0
          ? <Empty title="No account has a cloud library yet.">Grant it from a customer’s page: Configuration, Storage and processing. Their uploads then queue analysis here.</Empty>
          : customers.top.length === 0 ? <Empty title="Nobody is waiting.">When an account’s songs wait for a worker, the longest waits are listed here.</Empty>
          : <AdminTable caption="Accounts waiting longest" rows={customers.top} rowKey={(r) => r.workspace_id} sortKey="wsort"
            onOpen={customers.can_open ? (r) => r.user_id && go(adminPath('customers', [r.user_id])) : undefined}
            openLabel={(r) => `Open ${r.email ?? r.workspace_id}`} empty={null}
            cols={[
              { key: 'who', label: 'Account', render: (r) => r.email ?? <code>{r.workspace_id.slice(0, 13)}</code> },
              { key: 'jobs', label: 'Jobs waiting', numeric: true, sort: (r) => r.jobs },
              { key: 'since', label: 'Waiting since', render: (r) => <Time at={r.waiting_since} />, sort: (r) => r.waiting_since ?? 0 },
            ]} />}
        {!customers.can_open && customers.top.length > 0 && <p className="admin-soft">Opening a customer needs the Support, Billing or Admin role; workspace ids are shown instead.</p>}
      </>}
    </Section>
  );
}

function Kpi({ label, help, value, tone }: { label: string; help: string; value: number; tone?: 'warn' | 'bad' }) {
  return <div className="admin-kpi"><span className="admin-kpi-label">{label}<WhatsThis label={label}>{help}</WhatsThis></span><strong className={tone ? `admin-tone-${tone}` : undefined}><RollingCount value={value} format={(n) => n.toLocaleString()} /></strong></div>;
}

const BUDGET_WORDS = {
  unset: ['neutral', 'No budget set'], ok: ['ok', 'Within budget'], near: ['warn', 'Near the budget'],
  projected_over: ['warn', 'On course to go over'], over: ['bad', 'Over budget'],
} as const;

function CostSection({ cost, onChange, narrow }: { cost: Cost | Fail; onChange: () => void; narrow: boolean }) {
  const [detail, setDetail] = useState(false);
  const detailId = useId();
  if (failed(cost)) return <Section title="Cost" tour="workers-cost"><Problem error={cost.error} /></Section>;
  const b = cost.budget;
  const [tone, label] = BUDGET_WORDS[b.status];
  return (
    <Section title="Cost (estimate)" tour="workers-cost" help="Processing seconds the workers reported, times each pool’s hourly rate in infra/workers/pools.json. Modal also bills start-up and idle container time, so its invoice is the truth; this is for noticing trends early."
      actions={<BudgetForm current={b.monthly_usd} warn={b.warn_percent} version={b.version} onChange={onChange} />}>
      <div className="admin-kpis">
        <div className="admin-kpi"><span className="admin-kpi-label">Today, estimated</span><strong>{usd(cost.usd_today)}</strong></div>
        <div className="admin-kpi"><span className="admin-kpi-label">{cost.month}, estimated</span><strong>{usd(cost.usd_month)}</strong></div>
        <div className="admin-kpi"><span className="admin-kpi-label">Whole month at this pace<WhatsThis label="Whole month at this pace">This month so far, scaled to the whole month.</WhatsThis></span><strong>{usd(cost.projected_usd)}</strong></div>
        <div className="admin-kpi"><span className="admin-kpi-label">Monthly budget</span><strong>{b.monthly_usd ? `$${b.monthly_usd.toLocaleString()}` : 'None'}</strong><Badge tone={tone}>{label}</Badge></div>
      </div>
      {(b.status === 'over' || b.status === 'near' || b.status === 'projected_over') && <p className="admin-warning" role="status">
        {b.status === 'over' ? `The estimate for ${cost.month} is over the $${b.monthly_usd} budget.` : b.status === 'near' ? `The estimate has passed ${b.warn_percent}% of the $${b.monthly_usd} budget.` : `At this pace ${cost.month} ends near ${usd(cost.projected_usd)}, over the $${b.monthly_usd} budget.`} Look at which pool grows below; pausing a pool stops new work in it.
      </p>}
      {narrow && <>
        <ul className="admin-cost-list" aria-label={`Estimated cost per pool, ${cost.month}`}>{cost.pools.map((p) => <li key={p.pool}><span>{poolName(p.pool)}</span><strong>{usd(p.usd_month)}</strong></li>)}</ul>
        <button type="button" className="admin-disclosure" aria-expanded={detail} aria-controls={detailId} onClick={() => setDetail(!detail)}>Rates and processing time per pool</button>
      </>}
      {(!narrow || detail) && <div id={detailId}><AdminTable caption="Processing per pool" rows={cost.pools} rowKey={(p) => p.pool} sortKey="csort" empty={null}
        cols={[
          { key: 'pool', label: 'Pool', render: (p) => poolName(p.pool) },
          { key: 'rate', label: 'Rate an hour', numeric: true, render: (p) => usd(p.rate_per_hour), help: 'One worker of the pool for an hour, from infra/workers/pools.json.' },
          { key: 'today', label: 'Processing today', numeric: true, render: (p) => hours(p.seconds_today), sort: (p) => p.seconds_today },
          { key: 'usd_today', label: 'Today', numeric: true, render: (p) => usd(p.usd_today) },
          { key: 'month', label: 'This month', numeric: true, render: (p) => hours(p.seconds_month), sort: (p) => p.seconds_month },
          { key: 'usd_month', label: 'Month', numeric: true, render: (p) => usd(p.usd_month), sort: (p) => p.usd_month ?? 0 },
        ]} /></div>}
      <p className="admin-soft">Days and months are UTC. Figures as of <Time at={cost.as_of} /> (counted at most every two minutes).</p>
    </Section>
  );
}

function Explainer() {
  return (
    <Section title="How the cloud studio works" tour="workers-explainer">
      <details className="admin-explainer">
        <summary>Read it once: from upload to export, and which pool does what</summary>
        <ol className="admin-steps">
          <li><strong>Upload.</strong> A customer with a cloud library uploads songs straight to object storage (R2). The API checks each file and queues its analysis.</li>
          <li><strong>Analysis</strong> (<code>analyse.song</code>, CPU heavy): tempo, beat grid, key, sections, loudness. A song joins a server mix only once analysed.</li>
          <li><strong>Transitions</strong> (<code>seam.render</code>, CPU heavy): each hand-off of a server mix is planned and rendered the local app’s way.</li>
          <li><strong>Playback files</strong> (<code>play.proxy</code>, CPU light): a lossless file per song, cut at the transitions, played gaplessly in the browser.</li>
          <li><strong>Export</strong> (<code>export.render</code>, Export pool): one file of the whole mix, up to two hours of work.</li>
          <li><strong>Stems</strong> (GPU pool): not deployed; waits for the Demucs licence decision.</li>
        </ol>
        <p>Workers are Modal functions. Each registers with the <strong>worker gateway</strong>, claims jobs from its pool, fetches and stores files through short-lived signed links, and reports back. Nothing starts them unless the <strong>autoscaler</strong> (part of <code>selecta maintain</code>) has the Modal token; it scales each pool to the work waiting and to zero when idle, so idle costs nothing.</p>
      </details>
    </Section>
  );
}
