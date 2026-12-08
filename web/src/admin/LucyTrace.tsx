import { Problem } from './ui';
import { errorText } from '../errors';
import { useId, useState } from 'react';
import { DataTable } from '../ui/DataTable';
import { AdminFetch } from './adminApi';
import { Panel } from './parts';

// One Lucy turn's plans for staff (ADR-0490 LR-0490-09, flag `lucy.staff_trace`): the operations
// in order, how each ended, the shape of what each was given, counts, timings, the model and what
// its calls cost. Nothing a person wrote and no song title is ever stored, so none can show here:
// words read <text>, steps are s1, s2 and so on. Each look is audited (support.diagnostics.read).

type TraceStep = {
  id: string; operation: string; status: string; dependencies: string[]; input: unknown;
  output: { kind: string | null; type: string | null; count: number | null } | null;
  notices: number; error: boolean; skipped: boolean; reused: boolean; started_ms: number; duration_ms: number;
};
type TracePlan = {
  plan: number; kind: string; deployment: string | null; tier: string | null; request_class: string | null;
  slice: string; ok: boolean; duration_ms: number; tokens_in: number; tokens_out: number; cost_usd: number;
  steps: TraceStep[]; issues: { code: string }[];
};
type Trace = { turn: string; plans: TracePlan[] };

export const TRACE_NEEDS = 'support.diagnostics.read';

const KIND_WORDS: Record<string, string> = { plan: 'written by the model', builtin: 'built-in planner, no model', rerun: 'card rerun, no model' };

function planLine(plan: TracePlan): string {
  const parts = [
    KIND_WORDS[plan.kind] ?? plan.kind,
    plan.deployment ? `model ${plan.deployment}` : '',
    [plan.tier, plan.request_class].filter(Boolean).join(', '),
    plan.slice ? `page ${plan.slice}` : '',
    `${plan.tokens_in.toLocaleString()} tokens in, ${plan.tokens_out.toLocaleString()} out`,
    `$${plan.cost_usd.toFixed(4)}`,
    `${plan.duration_ms} ms`,
    plan.ok ? 'every step worked' : 'not every step worked',
  ];
  return parts.filter(Boolean).join(' · ');
}

const outcome = (step: TraceStep) => (step.error ? 'error' : step.skipped ? 'skipped' : step.reused ? 'reused' : step.status);
const output = (step: TraceStep) => (step.output ? [step.output.count ?? '', step.output.type ?? step.output.kind ?? ''].join(' ').trim() : '');

export function LucyTraceLookup({ api }: { api: AdminFetch }) {
  const ids = useId();
  const [turn, setTurn] = useState('');
  const [trace, setTrace] = useState<Trace | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const look = async () => {
    const id = turn.trim();
    if (!id) return;
    setBusy(true);
    setError('');
    try {
      setTrace(await api<Trace>(`/admin/lucy/traces/${encodeURIComponent(id)}`));
    } catch (problem) {
      setTrace(null);
      setError(errorText(problem) || 'That trace could not be read.');
    } finally {
      setBusy(false);
    }
  };
  const cost = trace ? trace.plans.reduce((sum, plan) => sum + plan.cost_usd, 0) : 0;
  return (
    <Panel title="Lucy turn trace">
      <form className="admin-inline-form" role="search" onSubmit={(event) => { event.preventDefault(); void look(); }}>
        <label htmlFor={`${ids}-turn`}>Turn id</label>
        <input id={`${ids}-turn`} value={turn} onChange={(event) => setTurn(event.target.value)} maxLength={64} autoComplete="off" spellCheck={false} />
        <button type="submit" className="primary" disabled={busy || !turn.trim()}>{busy ? 'Looking…' : 'Look up'}</button>
      </form>
      <Problem error={error} />
      {trace && !trace.plans.length && <p role="status">No trace for that turn. Traces are kept 30 days.</p>}
      {trace && trace.plans.length > 0 && <p role="status">{trace.plans.length} {trace.plans.length === 1 ? 'plan' : 'plans'}, ${cost.toFixed(4)} in all.</p>}
      {trace?.plans.map((plan) => (
        <section key={plan.plan} aria-label={`Plan ${plan.plan}`}>
          <h3>Plan {plan.plan}</h3>
          <p>{planLine(plan)}</p>
          {plan.issues.length > 0 && <p className="admin-error">Refused before it ran: {plan.issues.map((issue) => issue.code).join(', ')}</p>}
          <DataTable stacked="auto" caption={`Plan ${plan.plan} steps`} rows={plan.steps} rowKey={(step) => step.id} empty="No step ran."
            columns={[
              { key: 'id', label: 'Step' },
              { key: 'operation', label: 'Operation' },
              { key: 'status', label: 'Result', render: outcome },
              { key: 'dependencies', label: 'Reads', render: (step) => step.dependencies.join(', ') },
              { key: 'input', label: 'Given', render: (step) => JSON.stringify(step.input) },
              { key: 'output', label: 'Made', render: output },
              { key: 'notices', label: 'Notices', numeric: true },
              { key: 'duration_ms', label: 'Took (ms)', numeric: true },
            ]} />
        </section>
      ))}
    </Panel>
  );
}
