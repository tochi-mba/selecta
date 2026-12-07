import { countOf } from '../ui/format';
import { FormEvent, useState } from 'react';
import { useLoad } from './parts';
import { AdminRoute, setQuery } from './route';
import { useConsole } from './safety';
import { Badge, Problem, Section, Skeleton, words } from './ui';

type TodoItem = { id: string; title: string; area: string; status: string; priority: string; who: string; created: string; source: string; commit: string; body: string; cut: boolean };
type Answer = { found: boolean; items: TodoItem[]; total: number; counts: Record<string, number>; areas: string[] };

const STATUSES = [['', 'Not done yet'], ['open', 'Open'], ['doing', 'Doing'], ['blocked', 'Blocked'], ['done', 'Done'], ['dropped', 'Dropped']] as const;
const WHO = [['', 'Anyone'], ['claude', 'Claude'], ['owner', 'The owner'], ['either', 'Either']] as const;
const TONE: Record<string, 'ok' | 'warn' | 'bad' | 'neutral'> = { now: 'bad', high: 'warn', normal: 'neutral', later: 'neutral' };

/** The address for the filters, with empty ones left out. */
function todoQuery(values: { status?: string; area?: string; who?: string; q?: string }) {
  return new URLSearchParams(Object.entries(values).filter(([, value]) => value) as [string, string][]).toString();
}

/**
 * admin.todo_page: the repo's to-do list (docs/todo/items), read only. Filters stay in the
 * address; adding, closing and editing items stays in the repo (scripts/todo.py).
 */
export function TodoPage({ route }: { route: AdminRoute }) {
  const { api } = useConsole();
  const status = route.query.get('status') ?? '';
  const area = route.query.get('area') ?? '';
  const who = route.query.get('who') ?? '';
  const q = route.query.get('q') ?? '';
  const [typed, setTyped] = useState(q);
  const data = useLoad(() => api<Answer>(`/admin/todo?${todoQuery({ status, area, who, q })}`), [api, status, area, who, q]);
  const search = (event: FormEvent) => { event.preventDefault(); setQuery({ q: typed.trim() || undefined }); };
  const answer = data.data;
  if (data.error) return <Problem error={data.error} onRetry={() => void data.reload()} />;
  if (!answer) return <Skeleton rows={6} label="Loading the to-do list" />;
  const left = (answer.counts.open ?? 0) + (answer.counts.doing ?? 0) + (answer.counts.blocked ?? 0);
  return (
    <div className="admin-page">
      <Section title="To-do" tour="todo-filters" help="The repo’s to-do list, as it was when this build was made. Read only: items are added and closed in the repo with scripts/todo.py.">
        {!answer.found && <p className="admin-warning" role="note">This build has no to-do files: the service image copies docs/todo/items in, so the API was built without them.</p>}
        <p>{left} not done yet: {answer.counts.open ?? 0} open, {answer.counts.doing ?? 0} doing, {answer.counts.blocked ?? 0} blocked. {answer.counts.done ?? 0} done, {answer.counts.dropped ?? 0} dropped.</p>
        <form className="admin-inline-form" aria-label="Filter the to-do list" onSubmit={search}>
          <label>Status<select value={status} onChange={(event) => setQuery({ status: event.target.value || undefined })}>{STATUSES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
          <label>Area<select value={area} onChange={(event) => setQuery({ area: event.target.value || undefined })}><option value="">Every area</option>{answer.areas.map((name) => <option key={name} value={name}>{words(name)}</option>)}</select></label>
          <label>Who<select value={who} onChange={(event) => setQuery({ who: event.target.value || undefined })}>{WHO.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
          <label>Search<input type="search" value={typed} onChange={(event) => setTyped(event.target.value)} maxLength={200} /></label>
          <button type="submit">Search</button>
        </form>
      </Section>
      <Section title={`${countOf(answer.total, 'item')}`} tour="todo-list">
        {answer.items.length === 0 ? <p className="admin-note">No item matches.</p>
          : <ul className="admin-todo">{answer.items.map((item) => (
            <li key={item.id}>
              <details>
                <summary><strong>{item.title}</strong> <Badge tone={TONE[item.priority] ?? 'neutral'}>{words(item.priority)}</Badge> <Badge tone={item.status === 'done' ? 'ok' : item.status === 'blocked' ? 'warn' : 'neutral'}>{words(item.status)}</Badge></summary>
                <dl className="admin-facts">
                  <div><dt>Id</dt><dd><code>{item.id}</code></dd></div>
                  <div><dt>Area</dt><dd>{words(item.area)}</dd></div>
                  <div><dt>Who</dt><dd>{words(item.who)}</dd></div>
                  <div><dt>Filed</dt><dd>{item.created}{item.source ? `, ${item.source}` : ''}</dd></div>
                  {item.commit && <div><dt>Commit</dt><dd><code>{item.commit}</code></dd></div>}
                </dl>
                <p className="admin-todo-body">{item.body}{item.cut ? ' …' : ''}</p>
              </details>
            </li>
          ))}</ul>}
        {answer.total > answer.items.length && <p className="admin-note">Showing the first {answer.items.length}; narrow the filters to see the rest.</p>}
      </Section>
    </div>
  );
}
