import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { countOf } from '../ui/format';
import { AdminError } from './adminApi';
import { useLoad } from './parts';
import { AdminRoute, setQuery } from './route';
import { useConsole } from './safety';
import { AdminTable, Badge, Empty, Problem, Section, Skeleton, Time, words } from './ui';

// The must-have survey's tally (flag `admin.must_have_survey`; the server side is
// src/selecta/survey). Sean Ellis's question as Superhuman used it: the share of members who
// would be "very disappointed" without SelectaDJ, against a 40% bar, then what members wrote,
// with the very disappointed first (what they love) and the somewhat disappointed next (what
// holds them back).
//
// The counts need `platform.dashboard.read`. Members' own words need `accounts.read_metadata`,
// and the server writes each read of them to the audit log; a role without it sees the counts and
// one line saying why the words are not shown. No account is ever named here. Read only: nothing
// on this page changes anything.

export type Feeling = 'very_disappointed' | 'somewhat_disappointed' | 'not_disappointed' | 'no_longer_use';
export type Summary = {
  answered: number; still_using: number; counts: Record<Feeling, number>;
  share_very: number | null; share_very_of_all: number | null; meets_bar: boolean; enough_answers: boolean; label?: string;
};
export type SurveyTally = {
  survey: string; as_of: number; bar: number; min_sample: number; feelings: Feeling[];
  all: Summary; plans: Record<string, Summary>; not_now: { once: number; closed: number };
  asked_after: { blends: number; days: number; span_days: number }; kept_days: number;
};
type Answer = { answered_at: number; plan: string; who_benefits: string | null; main_benefit: string | null; improve: string | null };
type AnswerPage = { feeling: Feeling; plan: string | null; total: number; answers: Answer[]; next_offset: number | null };

const NEEDS_WORDS = 'accounts.read_metadata';
const PAGE = 25;

/** Each answer to the first question: its words, and how the method reads what that group wrote. */
export const GROUPS: { id: Feeling; label: string; reading: string; open: boolean }[] = [
  { id: 'very_disappointed', label: 'Very disappointed', reading: 'Who loves SelectaDJ, and why, in their words. Build for these members first.', open: true },
  { id: 'somewhat_disappointed', label: 'Somewhat disappointed', reading: 'What holds them back. Listen most to the ones whose main benefit matches the very disappointed.', open: true },
  { id: 'not_disappointed', label: 'Not disappointed', reading: 'The least likely to be won over. Read for patterns, not for a to-do list.', open: false },
  { id: 'no_longer_use', label: 'I no longer use it', reading: 'They have stopped using SelectaDJ. Left out of the share.', open: false },
];

const percent = (share: number) => `${Math.round(share * 100)}%`;

/** The one sentence at the top: the share against the bar, or why there is none yet. It is only
 * ever green when the bar is met with enough answers to trust it. */
export function shareWords(summary: Summary, bar: number, minSample: number): { level: 'ok' | 'partial'; text: string } {
  if (summary.answered === 0) return { level: 'partial', text: 'No answers yet.' };
  if (summary.share_very === null) return { level: 'partial', text: `${countOf(summary.answered, 'member')} answered, and none of them still uses SelectaDJ.` };
  const of = `${summary.counts.very_disappointed} of the ${summary.still_using} who still use it`;
  const against = summary.meets_bar ? `That meets the ${percent(bar)} bar.` : `The bar is ${percent(bar)}.`;
  const thin = summary.enough_answers ? '' : ` With fewer than ${minSample} answers, read this as a direction, not a result.`;
  return {
    level: summary.meets_bar && summary.enough_answers ? 'ok' : 'partial',
    text: `${percent(summary.share_very)} would be very disappointed without SelectaDJ (${of}). ${against}${thin}`,
  };
}

export function SurveyPage({ route }: { route: AdminRoute }) {
  const { api, can } = useConsole();
  const loaded = useLoad(() => api<{ tally: SurveyTally }>('/admin/survey/must-have'), [api]);
  const tally = loaded.data?.tally;
  const planId = useId();
  if (!tally) {
    return <div className="admin-page"><Problem error={loaded.error} onRetry={() => void loaded.reload()} />{!loaded.error && <Skeleton rows={5} label="Loading the survey" />}</div>;
  }
  const asked = route.query.get('plan') ?? '';
  const plan = asked in tally.plans ? asked : '';
  const summary = plan ? tally.plans[plan] : tally.all;
  const planName = (id: string) => tally.plans[id]?.label ?? words(id);
  const headline = shareWords(summary, tally.bar, tally.min_sample);
  const rows = GROUPS.map((group) => ({ ...group, count: summary.counts[group.id] ?? 0 }));
  return (
    <div className="admin-page">
      <Problem error={loaded.error} onRetry={() => void loaded.reload()} />
      <p className={`admin-headline ${headline.level}`} data-tour="survey-share" role="status">
        {headline.text} <small className="admin-soft">Counted <Time at={tally.as_of} />.</small>
      </p>
      <div className="admin-filters" data-tour="survey-plan">
        <label htmlFor={planId}>Plan when they answered
          <select id={planId} value={plan} onChange={(event) => setQuery({ plan: event.target.value || undefined })}>
            <option value="">All plans</option>
            {Object.keys(tally.plans).map((id) => <option key={id} value={id}>{planName(id)}</option>)}
          </select>
        </label>
      </div>
      <div className="admin-kpis">
        <Figure label="Very disappointed" value={summary.share_very === null ? 'No share yet' : percent(summary.share_very)} note={`Of members who still use it. The bar is ${percent(tally.bar)}.`} />
        <Figure label="Answers" value={summary.answered.toLocaleString()} note={`${tally.min_sample} or more before the share can be trusted.`} />
        <Figure label="Of everyone who answered" value={summary.share_very_of_all === null ? 'No share yet' : percent(summary.share_very_of_all)} note="The same count with “I no longer use it” included." />
      </div>
      <Section title="Answers" tour="survey-counts" help="How members answered “How would you feel if you could no longer use SelectaDJ?”. The share beside each is of everyone who answered.">
        <AdminTable
          caption="Answers to the first question" rows={rows} rowKey={(row) => row.id} empty={<Empty title="No answers yet." />}
          cols={[
            { key: 'label', label: 'Answer' },
            { key: 'count', label: 'Members', numeric: true, render: (row) => row.count.toLocaleString() },
            { key: 'share', label: 'Share', numeric: true, render: (row) => (summary.answered ? percent(row.count / summary.answered) : '') },
          ]}
        />
        <p className="admin-note">
          Members are asked once, after at least {tally.asked_after.blends} transitions were made for them, on at least {tally.asked_after.days} days, the first and last at least {tally.asked_after.span_days} days apart, and never while their music plays or a room is open.
          {' '}{countOf(tally.not_now.once, 'member')} said Not now and may be asked once more; {countOf(tally.not_now.closed, 'member')} said it twice and will not be asked again. Not now is counted for every plan together.
          {' '}Answers are kept for {Math.round(tally.kept_days / 365)} years, or until the account is deleted.
        </p>
      </Section>
      <Section title="What members wrote" tour="survey-words" help="Their answers to the three open questions: who SelectaDJ suits, its main benefit, and what to improve. No account is named.">
        {can(NEEDS_WORDS)
          ? GROUPS.map((group) => <Wrote key={`${group.id}-${plan}`} group={group} plan={plan} count={summary.counts[group.id] ?? 0} planName={planName} />)
          : <Empty title="Your role shows the counts.">What members wrote is shown to roles that can open customer records, and each read of it is in the audit log.</Empty>}
      </Section>
    </div>
  );
}

function Figure({ label, value, note }: { label: string; value: string; note: string }) {
  return <div className="admin-kpi"><span className="admin-kpi-label">{label}</span><strong>{value}</strong><small className="admin-soft">{note}</small></div>;
}

/** What the members who chose one answer wrote, newest first, a page at a time. The first two
 * groups are open from the start; the others load when opened. */
function Wrote({ group, plan, count, planName }: { group: (typeof GROUPS)[number]; plan: string; count: number; planName: (id: string) => string }) {
  const { api } = useConsole();
  const [open, setOpen] = useState(group.open);
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const latest = useRef(0);
  const listId = useId();
  const load = useCallback(async (offset: number) => {
    const mine = ++latest.current;
    setBusy(true); setError('');
    const query = new URLSearchParams({ feeling: group.id, limit: String(PAGE), offset: String(offset) });
    if (plan) query.set('plan', plan);
    try {
      const { page } = await api<{ page: AnswerPage }>(`/admin/survey/must-have/answers?${query.toString()}`);
      if (mine !== latest.current) return;
      setAnswers((had) => (offset === 0 ? page.answers : [...had, ...page.answers]));
      setTotal(page.total); setNext(page.next_offset);
    } catch (problem) {
      if (mine === latest.current) setError(problem instanceof AdminError ? problem.message : (problem as Error).message);
    } finally { if (mine === latest.current) setBusy(false); }
  }, [api, group.id, plan]);
  useEffect(() => { if (open && total === null) void load(0); }, [open, total, load]);
  return (
    <div className="admin-bulk">
      <h3>{group.label} <Badge>{count.toLocaleString()}</Badge></h3>
      <p className="admin-note">{group.reading}</p>
      <div className="admin-actions">
        <button type="button" className="quiet" aria-expanded={open} aria-controls={listId} onClick={() => setOpen(!open)}>{open ? 'Hide what they wrote' : 'Show what they wrote'}</button>
      </div>
      <div id={listId} hidden={!open}>
        <Problem error={error} onRetry={() => void load(answers.length)} />
        {open && total === null && !error && <Skeleton rows={2} label={`Loading what the ${group.label} group wrote`} />}
        {open && total === 0 && <Empty title="Nothing written yet.">Members who chose this answer and left the open questions empty are in the counts above.</Empty>}
        {answers.length > 0 && (
          <ul className="admin-list admin-pieces">{answers.map((answer, index) => (
            <li key={`${answer.answered_at}-${index}`} data-lift="row">
              <p className="admin-note">{planName(answer.plan)} plan · answered <Time at={answer.answered_at} /></p>
              <dl className="admin-facts">
                {answer.who_benefits && <div><dt>Who would benefit most</dt><dd>{answer.who_benefits}</dd></div>}
                {answer.main_benefit && <div><dt>Main benefit</dt><dd>{answer.main_benefit}</dd></div>}
                {answer.improve && <div><dt>How to improve</dt><dd>{answer.improve}</dd></div>}
              </dl>
            </li>
          ))}</ul>
        )}
        {total !== null && total > 0 && (
          <div className="admin-actions">
            <span className="admin-note" role="status">Showing {answers.length.toLocaleString()} of {total.toLocaleString()}.</span>
            {next !== null && <button type="button" disabled={busy} onClick={() => void load(next)}>{busy ? 'Loading…' : 'Show more'}</button>}
          </div>
        )}
      </div>
    </div>
  );
}
