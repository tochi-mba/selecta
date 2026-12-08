import { errorText } from '../errors';
import { ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { AdminError, bytes } from './adminApi';
import { adminPath, go, parseAdmin, setQuery } from './route';
import { useConsole } from './safety';
import { AdminTable, Badge, Empty, Problem, Section, Skeleton, Time, WhatsThis } from './ui';
import {
  Api, Browsers, duration, failed, Fail, Health, HealthAlert, MEANING, megabytes, Rule, RULE_TONE, RULE_WORDS, share, Uploads, Who, Window,
} from './serviceHealthTypes';

// The Service health page (doc 07b §7B.4, Service health): the API's own numbers, the upload
// pipeline and what members' browsers saw, for the last hour or day, with the four alert rules on
// top. One read every 30 seconds while the tab is open (`useVisiblePoll`); a failed read keeps the
// last good numbers, marked with their time. Each section can fail on its own.

const WINDOWS: { id: Window; label: string }[] = [{ id: 'hour', label: 'Last hour' }, { id: 'day', label: 'Last day' }];

export function ServiceHealthPage() {
  const { api } = useConsole();
  const [window_, setWindow] = useState<Window>(() => parseAdmin(window.location.pathname, window.location.search).query.get('window') === 'day' ? 'day' : 'hour');
  const [data, setData] = useState<Health | null>(null);
  const [readAt, setReadAt] = useState<number | null>(null);
  const [error, setError] = useState('');
  const latest = useRef(0);
  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const next = await api<Health>(`/admin/health?window=${window_}`);
      if (mine !== latest.current) return;
      setData(next); setReadAt(Date.now() / 1000); setError('');
    } catch (problem) {
      if (mine === latest.current) setError(problem instanceof AdminError ? problem.message : errorText(problem));
    }
  }, [api, window_]);
  useEffect(() => { void load(); }, [load]);
  useVisiblePoll(load, 30_000);
  const choose = (next: Window) => { setWindow(next); setQuery({ window: next === 'hour' ? undefined : next }); };
  if (!data) return error ? <Problem error={error} onRetry={() => void load()} /> : <Skeleton rows={8} label="Loading service health" />;
  const span = data.window === 'day' ? 'last day' : 'last hour';
  return (
    <div className="admin-page">
      <Headline rules={data.rules} />
      <div className="admin-actions" role="group" aria-label="Time window" data-tour="health-window">
        {WINDOWS.map((w) => <button key={w.id} type="button" aria-pressed={window_ === w.id} className={window_ === w.id ? 'primary' : undefined} onClick={() => choose(w.id)}>{w.label}</button>)}
      </div>
      <p className="admin-soft admin-asof" role="status">
        {error ? <><Badge tone="warn">Stale</Badge> As of <Time at={readAt} />. The last read failed: {error} <button type="button" className="quiet" onClick={() => void load()}>Try again</button></>
          : <>Checked <Time at={readAt} />; reads again every 30 seconds. Numbers are for the {span}.</>}
      </p>
      <Rules rules={data.rules} alerts={data.alerts} />
      <ApiSection api={data.api} span={span} />
      <UploadSection uploads={data.uploads} span={span} />
      <BrowserSection browsers={data.browsers} span={span} />
    </div>
  );
}

function Headline({ rules }: { rules: Rule[] | Fail }) {
  if (failed(rules)) return <p className="admin-headline problem" role="status">The alert rules couldn’t be read. The rest of the page is current.</p>;
  const firing = rules.filter((r) => r.state === 'firing');
  if (firing.length) return <p className="admin-headline problem" role="status">{firing.map((r) => `${r.label}: ${r.value}.`).join(' ')}</p>;
  if (rules.every((r) => r.state === 'unknown')) return <p className="admin-headline partial" role="status">Nothing has been measured yet: the API writes its numbers once a minute after it starts.</p>;
  return <p className="admin-headline ok" role="status">The service is healthy: no alert rule is firing.</p>;
}

function Kpi({ label, value, help, tone, extra }: { label: string; value: ReactNode; help: keyof typeof MEANING; tone?: 'warn' | 'bad'; extra?: ReactNode }) {
  const [means, todo] = MEANING[help];
  return (
    <div className="admin-kpi">
      <span className="admin-kpi-label">{label}<WhatsThis label={label}>{means} What to do: {todo}</WhatsThis></span>
      <strong className={tone ? `admin-tone-${tone}` : undefined}>{value}</strong>
      {extra && <small className="admin-soft">{extra}</small>}
    </div>
  );
}

function Rules({ rules, alerts }: { rules: Rule[] | Fail; alerts: HealthAlert[] | Fail }) {
  const link = adminPath('security', ['alerts']);
  return (
    <Section title="Alert rules" tour="health-rules" help="Each rule is checked every minute by the maintenance service, which raises a platform alert (and an operator email, when one is set up) at most once an hour while it fires. Here each is checked again on every read."
      actions={<a href={link} onClick={(event) => { event.preventDefault(); go(link); }}>Open Alerts</a>}>
      {failed(rules) ? <Problem error={rules.error} /> : (
        <ul className="admin-pieces">{rules.map((rule) => (
          <li key={rule.kind} data-lift="row">
            <div className="admin-pool-head"><strong>{rule.label}</strong><Badge tone={RULE_TONE[rule.state]}>{RULE_WORDS[rule.state]}</Badge></div>
            <p>{rule.value}. <span className="admin-soft">Fires at {rule.threshold}.</span></p>
            <p><span className="admin-soft">What this means: </span>{rule.means}</p>
            <p><span className="admin-soft">What to do: </span>{rule.todo}</p>
          </li>
        ))}</ul>
      )}
      {!failed(alerts) && alerts.length > 0 && <>
        <h3>Raised in the last day</h3>
        <ul className="admin-list">{alerts.slice(0, 8).map((a) => <li key={a.id} data-lift="row"><Time at={a.created_at} /> {a.summary} {!a.acknowledged_at && <Badge tone="warn">New</Badge>}</li>)}</ul>
      </>}
    </Section>
  );
}

function ApiSection({ api, span }: { api: Api | Fail; span: string }) {
  if (failed(api)) return <Section title="API" tour="health-api"><Problem error={api.error} /></Section>;
  const used = share(api.memory.now_bytes, api.memory.limit_bytes);
  const peak = share(api.memory.peak_bytes, api.memory.limit_bytes);
  const tone = (value: number | null) => (value === null ? undefined : value >= 0.85 ? 'bad' : value >= 0.7 ? 'warn' : undefined);
  return (
    <Section title="API" tour="health-api" help={`What each API process measured about itself in the ${span}: memory, starts, and how long requests took to their first byte.`}>
      <div className="admin-kpis">
        <Kpi label="Memory now" help="memory" tone={tone(used)} value={api.memory.now_bytes === null ? 'unknown' : `${megabytes(api.memory.now_bytes)} of ${megabytes(api.memory.limit_bytes)}`}
          extra={used !== null ? `${Math.round(used * 100)}%; limit from ${api.memory.limit_source ?? 'unknown'}` : `${api.live_processes} live processes`} />
        <Kpi label="Peak memory" help="peak" tone={tone(peak)} value={megabytes(api.memory.peak_bytes)} extra={peak !== null ? `${Math.round(peak * 100)}% of the limit` : undefined} />
        <Kpi label="Process starts" help="starts" value={api.restarts.starts.toLocaleString()} />
        <Kpi label="Ended without a clean stop" help="unclean" tone={api.restarts.unclean ? 'bad' : undefined} value={api.restarts.unclean.toLocaleString()} />
        <Kpi label="Requests" help="requests" value={api.total.requests.toLocaleString()} />
        <Kpi label="95th percentile" help="p95" tone={api.total.p95_ms !== null && api.total.p95_ms > 5000 ? 'bad' : api.total.p95_ms !== null && api.total.p95_ms > 1000 ? 'warn' : undefined} value={duration(api.total.p95_ms)}
          extra={`50th ${duration(api.total.p50_ms)}, 99th ${duration(api.total.p99_ms)}`} />
        <Kpi label="5xx answers" help="errors" tone={api.total.errors_5xx ? 'warn' : undefined} value={api.total.errors_5xx.toLocaleString()} />
        <Kpi label="Over 5 s / over 20 s" help="slow" tone={api.total.over_20s ? 'bad' : api.total.over_5s ? 'warn' : undefined} value={`${api.total.over_5s.toLocaleString()} / ${api.total.over_20s.toLocaleString()}`} />
      </div>
      {!api.measured && <Empty title="No request has been measured in this window yet.">Each API process writes its numbers once a minute after it starts, while admin.service_health is on.</Empty>}
      {api.groups.length > 0 && <AdminTable caption="Requests by route group" rows={api.groups} rowKey={(g) => g.group} sortKey="gsort" empty={null}
        cols={[
          { key: 'group', label: 'Route group', render: (g) => <code>{g.group}</code> },
          { key: 'requests', label: 'Requests', numeric: true, sort: (g) => g.requests, render: (g) => g.requests.toLocaleString() },
          { key: 'p50', label: '50th', numeric: true, sort: (g) => g.p50_ms ?? 0, render: (g) => duration(g.p50_ms) },
          { key: 'p95', label: '95th', numeric: true, sort: (g) => g.p95_ms ?? 0, render: (g) => duration(g.p95_ms), help: MEANING.p95[0] },
          { key: 'p99', label: '99th', numeric: true, sort: (g) => g.p99_ms ?? 0, render: (g) => duration(g.p99_ms) },
          { key: 'max', label: 'Longest', numeric: true, sort: (g) => g.max_ms ?? 0, render: (g) => duration(g.max_ms), optional: true },
          { key: 'errors', label: '5xx', numeric: true, sort: (g) => g.errors_5xx, render: (g) => g.errors_5xx.toLocaleString() },
          { key: 'slow', label: 'Over 5 s / 20 s', numeric: true, sort: (g) => g.over_5s, render: (g) => `${g.over_5s} / ${g.over_20s}` },
        ]} />}
      <h3>Slow routes</h3>
      {api.slow_routes.length === 0 ? <Empty title="No request took 5 seconds or more.">Routes with requests over 5 seconds are listed here, the slowest most often first.</Empty>
        : <AdminTable caption="Slow routes" rows={api.slow_routes} rowKey={(r) => r.route} sortKey="rsort" empty={null}
          cols={[
            { key: 'route', label: 'Route', render: (r) => <code>{r.route}</code> },
            { key: 'over_5s', label: 'Over 5 s', numeric: true, sort: (r) => r.over_5s },
            { key: 'over_20s', label: 'Over 20 s', numeric: true, sort: (r) => r.over_20s },
          ]} />}
      <h3>Processes</h3>
      {api.processes.length === 0 ? <Empty title="No API process has reported in this window.">A process writes a row when it starts and refreshes it every minute.</Empty>
        : <AdminTable caption="API processes" rows={api.processes} rowKey={(p) => p.process_id} sortKey="psort" empty={null}
          cols={[
            { key: 'host', label: 'Instance', render: (p) => <code>{p.host}</code> },
            { key: 'state', label: 'State', render: (p) => p.alive ? <Badge tone="ok">Live</Badge> : p.ended === 'clean' ? <Badge>Stopped cleanly</Badge> : <Badge tone="bad">Ended without a clean stop</Badge> },
            { key: 'started', label: 'Started', render: (p) => <Time at={p.started_at} />, sort: (p) => p.started_at },
            { key: 'seen', label: 'Last report', render: (p) => <Time at={p.stopped_at ?? p.last_seen_at} />, sort: (p) => p.last_seen_at },
            { key: 'memory', label: 'Memory', numeric: true, render: (p) => p.alive ? megabytes(p.memory_bytes) : 'none' },
            { key: 'peak', label: 'Peak', numeric: true, render: (p) => megabytes(p.peak_bytes), sort: (p) => p.peak_bytes ?? 0 },
          ]} />}
    </Section>
  );
}

function Named({ who, canOpen }: { who: Who; canOpen: boolean }) {
  if (!canOpen || !who.user_id) return <code>{who.workspace_id.slice(0, 13)}</code>;
  const link = adminPath('customers', [who.user_id]);
  return <a href={link} onClick={(event) => { event.preventDefault(); go(link); }}>{who.email ?? who.workspace_id}</a>;
}

function UploadSection({ uploads, span }: { uploads: Uploads | Fail; span: string }) {
  if (failed(uploads)) return <Section title="Upload pipeline" tour="health-uploads"><Problem error={uploads.error} /></Section>;
  const u = uploads;
  return (
    <Section title="Upload pipeline" tour="health-uploads" help={`From the upload sessions themselves for the ${span}, and from the check queue each API process counts. Checks run ${u.checks_at_once || 'without a limit'} at a time per process and wait at most ${Math.round(u.check_wait_s)} s for a turn.`}>
      <div className="admin-kpis">
        <Kpi label="Planned" help="planned" value={u.planned.toLocaleString()} />
        <Kpi label="Transfers finished" help="finished" value={u.finished.toLocaleString()} />
        <Kpi label="Accepted" help="accepted" value={u.accepted.toLocaleString()} />
        <Kpi label="Refused" help="refused" tone={u.refused ? 'warn' : undefined} value={u.refused.toLocaleString()} />
        <Kpi label="Waiting for a check" help="waiting_check" tone={u.waiting_for_check > 50 ? 'warn' : undefined} value={u.waiting_for_check.toLocaleString()} />
        <Kpi label="Checks waiting now" help="checks_waiting" tone={u.checks_waiting_now > 0 ? 'warn' : undefined} value={u.checks_waiting_now.toLocaleString()} />
        <Kpi label="Checks running now" help="checks_running" value={u.checks_running_now.toLocaleString()} />
        <Kpi label="Wait for a check" help="wait" value={u.check_wait_avg_s === null ? 'none' : `${duration(u.check_wait_avg_s * 1000)} on average`} extra={u.check_wait_max_s === null ? undefined : `longest ${duration(u.check_wait_max_s * 1000)}, ${u.check_waits.toLocaleString()} checks`} />
        <Kpi label="Busy refusals (429)" help="busy" tone={u.busy_429 ? 'warn' : undefined} value={u.busy_429.toLocaleString()} />
        <Kpi label="Accepted size" help="bytes" value={bytes(u.bytes_accepted)} extra={u.bytes_per_hour === null ? undefined : `${bytes(u.bytes_per_hour)} an hour`} />
      </div>
      {u.refused_by_code.length > 0 && <>
        <h3>Refused, by code</h3>
        <ul className="admin-list">{u.refused_by_code.map((r) => <li key={r.code}><code>{r.code}</code> {r.count.toLocaleString()}</li>)}</ul>
      </>}
      <h3>Accounts uploading most</h3>
      {u.accounts.length === 0 ? <Empty title="Nobody uploaded in this window.">The accounts with the most uploads are listed here.</Empty>
        : <AdminTable caption="Accounts uploading most" rows={u.accounts} rowKey={(a) => a.workspace_id} sortKey="usort" empty={null}
          cols={[
            { key: 'who', label: 'Account', render: (a) => <Named who={a} canOpen={u.can_open} /> },
            { key: 'uploads', label: 'Uploads', numeric: true, sort: (a) => a.uploads },
            { key: 'accepted', label: 'Accepted', numeric: true, sort: (a) => a.accepted },
            { key: 'refused', label: 'Refused', numeric: true, sort: (a) => a.refused },
            { key: 'bytes', label: 'Size accepted', numeric: true, sort: (a) => a.bytes_accepted, render: (a) => bytes(a.bytes_accepted) },
          ]} />}
      {!u.can_open && u.accounts.length > 0 && <p className="admin-soft">Naming an account needs the Support, Billing or Admin role; workspace ids are shown instead.</p>}
    </Section>
  );
}

function BrowserSection({ browsers, span }: { browsers: Browsers | Fail; span: string }) {
  if (failed(browsers)) return <Section title="What members’ browsers saw" tour="health-browsers"><Problem error={browsers.error} /></Section>;
  const b = browsers;
  return (
    <Section title="What members’ browsers saw" tour="health-browsers" help={`What signed-in browsers reported in the ${span} when they lost SelectaDJ and got it back (cloud.connection_reports). Only the kind and length of each episode are sent; no page, address or device.`}>
      <div className="admin-kpis">
        <Kpi label="Service not answering" help="unreachable" tone={b.unreachable ? 'warn' : undefined} value={b.unreachable.toLocaleString()} extra={`${b.accounts.toLocaleString()} accounts, ${b.closed_while_unreachable} pages closed meanwhile`} />
        <Kpi label="Typical length" help="episode_length" value={duration(b.median_ms)} extra={b.short_share === null ? undefined : `${Math.round(b.short_share * 100)}% under 30 s; longest ${duration(b.longest_ms)}`} />
        <Kpi label="Busiest five minutes" help="busiest" value={b.busiest_five_minutes ? b.busiest_five_minutes.count.toLocaleString() : 'none'} extra={b.busiest_five_minutes ? <Time at={b.busiest_five_minutes.at} /> : undefined} />
        <Kpi label="Browser offline" help="offline" value={b.offline.toLocaleString()} />
      </div>
      {b.unreachable === 0 ? <Empty title="No browser lost the service in this window.">When a browser can’t reach SelectaDJ and gets it back, the episode is counted here.</Empty> : <>
        <h3>How long each lasted</h3>
        <ul className="admin-list">{b.lengths.map((l) => <li key={l.label}>{l.label}: {l.count.toLocaleString()}</li>)}</ul>
        <h3>Accounts reporting most</h3>
        <AdminTable caption="Accounts reporting most" rows={b.accounts_top} rowKey={(a) => a.workspace_id} sortKey="bsort" empty={null}
          cols={[
            { key: 'who', label: 'Account', render: (a) => <Named who={a} canOpen={b.can_open} /> },
            { key: 'episodes', label: 'Episodes', numeric: true, sort: (a) => a.episodes },
          ]} />
      </>}
      {b.capped && <p className="admin-soft">Only the newest 5,000 reports are counted for this window.</p>}
    </Section>
  );
}
