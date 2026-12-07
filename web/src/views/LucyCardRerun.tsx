import { countOf } from '../ui/format';
import { useId, useState } from 'react';
import { ApiError } from '../api';
import { useFlags } from '../flags';
import { lucyTransport } from '../lucy/client';
import { editableFilters, rerunCard } from '../lucy/reruns';
import type { Card, CardFilter } from '../lucy/types';
import { humanize } from '../lucy/words';
import { Action } from '../ui/controls';

/** On a finished search or filter card in Cloud: change what it looked for and run it again, with
 * no model and nothing proposed or saved (flag `lucy.reruns`). Off, or in local mode, nothing shows. */

const OP_WORDS: Record<string, string> = {
  eq: 'is', ne: 'is not', contains: 'has', startsWith: 'starts with', gt: 'over', gte: 'at least',
  lt: 'under', lte: 'at most', fuzzy: 'is like',
};

function asText(value: unknown): string {
  if (value === null || value === undefined) return '';
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

/** What was typed, as the kind of value the filter had: a number stays a number. */
function typed(text: string, was: unknown): unknown {
  const trimmed = text.trim();
  if (typeof was === 'number' && trimmed !== '' && Number.isFinite(Number(trimmed))) return Number(trimmed);
  if (typeof was === 'boolean') return trimmed.toLowerCase() === 'true' || trimmed.toLowerCase() === 'yes';
  return trimmed;
}

export function CardRerun({ card }: { card: Card }) {
  const on = useFlags();
  const ids = useId();
  const filters = editableFilters(card);
  const [values, setValues] = useState<string[]>(() => filters.map((one) => asText(one.value)));
  const [said, setSaid] = useState('');
  const [problem, setProblem] = useState('');
  if (!on('lucy.reruns') || !lucyTransport() || card.status !== 'completed' || !card.plan || !filters.length) return null;
  const run = async () => {
    setProblem('');
    setSaid('');
    const next: CardFilter[] = filters.map((one, index) => ({ ...one, value: typed(values[index] ?? '', one.value) }))
      .filter((one) => one.field !== 'search' || String(one.value).trim() !== '');
    try {
      const answer = await rerunCard(card, next);
      const mine = answer.cards[card.step];
      const count = typeof mine?.count === 'number' ? mine.count : null;
      setSaid(count === null ? 'Done.' : `${countOf(count, 'result')} now.`);
    } catch (error) {
      setProblem(error instanceof ApiError && error.message ? error.message : 'That didn’t run. Try again in a moment.');
    }
  };
  return (
    <details className="lucy-card-details lucy-card-rerun">
      <summary>Change and run again</summary>
      <form onSubmit={(event) => event.preventDefault()}>
        {filters.map((one, index) => (
          <div className="field" key={`${one.field}-${index}`}>
            <label htmlFor={`${ids}-${index}`}>
              {one.field === 'search' ? 'Search for' : `${humanize(one.field)} ${OP_WORDS[one.op] ?? humanize(one.op)}`}
            </label>
            <input
              id={`${ids}-${index}`} value={values[index] ?? ''} maxLength={80} autoComplete="off" spellCheck={false}
              onChange={(event) => setValues((was) => was.map((text, at) => (at === index ? event.target.value : text)))}
            />
          </div>
        ))}
        <div className="row wrap">
          <Action working="Running again…" run={run}>Run again</Action>
          {said && <span className="hint" role="status">{said} Nothing was proposed or saved.</span>}
        </div>
        {problem && <p className="warn" role="alert">{problem}</p>}
      </form>
    </details>
  );
}
