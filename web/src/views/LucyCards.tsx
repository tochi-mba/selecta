import { countOf } from '../ui/format';
import { CSSProperties, useId, useRef, useState, useSyncExternalStore } from 'react';
import { feelOn, onFeelChange } from '../feel/root';
import { isSettled, PlanGroup } from '../lucy/reducer';
import { useRerunCard } from '../lucy/reruns';
import type { Card, Permission, Progress } from '../lucy/types';
import { CARD_WORDS, durationWords, humanize, valueWords } from '../lucy/words';
import { Action, Status } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { CardRerun } from './LucyCardRerun';
import { CardVisual } from './LucyVisuals';

/** What Lucy did on the way to an answer, one card per step. A card says its state in words as well
 * as with its mark, and stops moving once it's settled. Only a running step with no count to show
 * gets a quiet moving cue, and not even that when motion is turned down. */

const titleOf = (card: Card) => card.title || humanize(card.op) || 'A step';

/** Why a step never ran, as the words that follow "Skipped because". A reason that arrives as its
 * own sentence ("Skipped because step 'a' failed.") is not said twice. */
const skippedWords = (card: Card) => (card.skipped_because ?? '').replace(/^skipped because\s+/i, '').trim();

function countWords(card: Card): string {
  const total = typeof card.count === 'number' ? card.count : null;
  const shown = typeof card.returned === 'number' ? card.returned : null;
  if (total !== null && shown !== null && shown < total) return `Showing ${shown} of ${total}${card.capped ? ', the list was cut short' : ''}`;
  if (total !== null) return `${countOf(total, 'result')}${card.capped ? ', the list was cut short' : ''}`;
  if (shown !== null) return `Showing ${shown}${card.capped ? ', the list was cut short' : ''}`;
  return '';
}

function progressWords(progress: Progress): string {
  const unit = progress.unit ? ` ${progress.unit}` : '';
  return typeof progress.total === 'number' ? `${progress.done} of ${progress.total}${unit}` : `${progress.done}${unit} so far`;
}

function ProgressLine({ progress }: { progress: Progress }) {
  const total = typeof progress.total === 'number' && progress.total > 0 ? progress.total : null;
  return (
    <div className="lucy-progress-line">
      {total !== null && (
        <span className="lucy-progress" aria-hidden="true"><i style={{ transform: `scaleX(${Math.min(1, Math.max(0, progress.done / total))})` }} /></span>
      )}
      <span className="hint">{progressWords(progress)}</span>
    </div>
  );
}

function statusLabel(card: Card): string {
  const words = CARD_WORDS[card.status]?.words ?? humanize(card.status);
  return card.status === 'retrying' || (card.attempt > 1 && !isSettled(card.status)) ? `${words} (attempt ${card.attempt})` : words;
}

/** Short preview labels pulled from a step's visual (search queries, filter values, or proposed mix name)
 * so two collapsed "Searching your library" rows are immediately distinguishable before opening. */
function cardHints(card: Card): string[] {
  const visual = card.visual && typeof card.visual === 'object' ? card.visual as Record<string, unknown> : null;
  if (!visual) return [];
  const filters = Array.isArray(visual.filters) ? visual.filters : [];
  const terms: string[] = [];
  for (const item of filters) {
    if (!item || typeof item !== 'object') continue;
    const rec = item as Record<string, unknown>;
    const val = valueWords(rec.value);
    if (!val || val === 'unknown') continue;
    const field = typeof rec.field === 'string' ? rec.field : '';
    terms.push(field && field !== 'search' ? `${humanize(field)}: ${val}` : val);
  }
  if (terms.length > 0) return terms;
  if (typeof visual.name === 'string' && visual.name.trim()) return [visual.name.trim()];
  return [];
}

function hasVisualBody(card: Card): boolean {
  const visual = card.visual && typeof card.visual === 'object' ? card.visual as Record<string, unknown> : null;
  if (!visual || Object.keys(visual).length === 0) return false;
  return true;
}

export function ActivityCard({ card: given, still, index = 0, defaultExpanded = true }: {
  card: Card;
  still: boolean;
  index?: number;
  defaultExpanded?: boolean;
}) {
  // a card's filter edit (lucy.reruns) shows its new result over the one Lucy's turn left
  const card = useRerunCard(given);
  const [expanded, setExpanded] = useState(defaultExpanded);
  const bodyId = useId();
  const kind = CARD_WORDS[card.status]?.kind ?? 'planned';
  const settled = isSettled(card.status);
  // a step seen running here that has now really finished draws its result in once; one that was
  // already finished when the card appeared is simply shown
  const sawRunning = useRef(!settled);
  const justDone = sawRunning.current && card.status === 'completed';
  const counted = countWords(card);
  const notices = Array.isArray(card.notices) ? card.notices : [];
  const skipped = skippedWords(card);
  const hints = cardHints(card);
  // a card with a title of its own already says what the step is; the step's own name is shown
  // only when it is the one name the card has
  const named = !card.title && !!card.op;
  const hasDetails = notices.length > 0 || !!card.error || !!skipped || card.attempt > 1 || typeof card.duration_ms === 'number' || !!card.note || named;
  const expandable = hasVisualBody(card) || hasDetails || !!card.error || !!skipped;
  return (
    <article className={`lucy-card is-${card.status}${expanded ? ' is-open' : ''}`} aria-label={`${titleOf(card)}: ${statusLabel(card)}`} style={{ '--i': index } as CSSProperties}>
      <header className="lucy-card-head">
        {expandable ? (
          <button
            type="button"
            className="lucy-card-toggle"
            aria-expanded={expanded}
            aria-controls={bodyId}
            onClick={() => setExpanded((was) => !was)}
          >
            <span className="lucy-card-heading">
              <Status kind={kind}>{statusLabel(card)}</Status>
              <span className="lucy-card-title" dir="auto">{titleOf(card)}</span>
              {!expanded && hints.slice(0, 2).map((hint) => (
                <span key={hint} className="lucy-milestone-query" dir="auto">{hint}</span>
              ))}
            </span>
            <span className="lucy-card-meta">
              {counted && <span className="lucy-card-count">{counted}</span>}
              <Icon name={expanded ? 'up' : 'down'} size="compact" className="lucy-chevron" />
            </span>
          </button>
        ) : (
          <>
            <h4 dir="auto">{titleOf(card)}</h4>
            <Status kind={kind}>{statusLabel(card)}</Status>
          </>
        )}
      </header>
      {!settled && card.progress && <ProgressLine progress={card.progress} />}
      {!settled && !card.progress && !still && <span className="lucy-indeterminate" aria-hidden="true"><i /></span>}
      {!expandable && counted && <p className="lucy-card-count">{counted}</p>}
      {(!expandable || expanded) && (
        <div id={bodyId} className="lucy-card-body">
          {card.status === 'failed' && card.error && <p className="warn">{card.error}</p>}
          {card.status === 'skipped' && skipped && <p className="hint">Skipped because {skipped}</p>}
          <CardVisual card={card} drawn={justDone} />
          <CardRerun card={card} />
          {hasDetails && (
            <details className="lucy-card-details">
              <summary>Details</summary>
              <dl className="lucy-facts">
                {card.note && <div><dt>Note</dt><dd dir="auto">{card.note}</dd></div>}
                {named && <div><dt>Step</dt><dd>{humanize(card.op)}</dd></div>}
                {card.attempt > 0 && <div><dt>Attempt</dt><dd>{card.attempt}</dd></div>}
                {typeof card.duration_ms === 'number' && <div><dt>Took</dt><dd>{durationWords(card.duration_ms)}</dd></div>}
                {skipped && <div><dt>Skipped because</dt><dd>{skipped}</dd></div>}
                {card.error && <div><dt>What went wrong</dt><dd>{card.error}</dd></div>}
              </dl>
              {notices.length > 0 && <ul className="lucy-warnings">{notices.map((notice, idx) => <li key={idx}>{notice}</li>)}</ul>}
            </details>
          )}
        </div>
      )}
    </article>
  );
}

/** The few steps worth seeing without opening the plan: what's going on now, what went wrong, and
 * the last thing finished. A short plan shows every step. */
function milestones(cards: Card[]): Card[] {
  if (cards.length <= 4) return cards;
  const live = cards.filter((card) => !isSettled(card.status));
  const failed = cards.filter((card) => card.status === 'failed');
  const done = cards.filter((card) => card.status === 'completed').slice(-1);
  const picked = new Set([...failed, ...live.slice(0, 2), ...done]);
  return cards.filter((card) => picked.has(card));
}

export function PlanGroupView({ group, cards, still }: { group: PlanGroup; cards: Card[]; still: boolean }) {
  const [open, setOpen] = useState(false);
  const [focusedStep, setFocusedStep] = useState<string | null>(null);
  const regionId = useId();
  if (!cards.length) return null;
  const done = cards.filter((card) => card.status === 'completed').length;
  const failed = cards.filter((card) => card.status === 'failed').length;
  const working = cards.find((card) => card.status === 'running' || card.status === 'progress' || card.status === 'retrying');
  const settled = group.done || cards.every((card) => isSettled(card.status));
  const summary = settled
    ? `${done} of ${countOf(cards.length, 'step')} done${failed ? `, ${failed} didn’t work` : ''}${group.duration_ms ? ` · took ${durationWords(group.duration_ms)}` : ''}`
    : working ? `Working on: ${titleOf(working)} (${done} of ${cards.length} done)` : `${done} of ${countOf(cards.length, 'step')} done`;
  const short = milestones(cards);
  const toggleAll = () => {
    setFocusedStep(null);
    setOpen((was) => !was);
  };
  const openStep = (stepKey: string) => {
    setFocusedStep(stepKey);
    setOpen(true);
  };
  return (
    // a group, not a landmark: there is one for every request, and a page of identically named
    // regions is noise to anyone moving by landmark
    <section className={`lucy-plan ${settled ? 'is-settled' : 'is-live'}`} role="group" aria-label="Lucy’s steps">
      <div className="lucy-plan-head">
        <p className="lucy-plan-summary">{summary}</p>
        <button type="button" className="quiet lucy-plan-toggle" aria-expanded={open} aria-controls={regionId} onClick={toggleAll}>
          <span>{open ? 'Show less' : `Show all ${countOf(cards.length, 'step')}`}</span>
          <Icon name={open ? 'up' : 'down'} size="compact" className="lucy-chevron" />
        </button>
      </div>
      <div id={regionId}>
        {open
          // opening the plan lays its cards out one after another (feel.css data-stagger, capped)
          ? (
            <div className="lucy-cards" data-stagger>
              {cards.map((card, index) => {
                const key = `${card.plan}/${card.step}`;
                return (
                  <ActivityCard
                    key={`${key}:${focusedStep ?? 'all'}`}
                    card={card}
                    still={still}
                    index={index}
                    defaultExpanded={focusedStep === null || focusedStep === key}
                  />
                );
              })}
            </div>
          )
          : (
            <ol className="lucy-milestones">
              {short.map((card) => {
                const key = `${card.plan}/${card.step}`;
                const hints = cardHints(card);
                const extra = hints.length > 2 ? hints.length - 2 : 0;
                const countText = countWords(card);
                return (
                  <li key={key}>
                    <button type="button" className="lucy-milestone-btn" onClick={() => openStep(key)}>
                      <Status kind={CARD_WORDS[card.status]?.kind ?? 'planned'}>{statusLabel(card)}</Status>
                      <span className="lucy-milestone-title" dir="auto">{titleOf(card)}</span>
                      {hints.slice(0, 2).map((hint) => (
                        <span key={hint} className="lucy-milestone-query" dir="auto">{hint}</span>
                      ))}
                      {extra > 0 && <span className="lucy-milestone-query">+{extra}</span>}
                      <span className="lucy-milestone-tail">
                        {countText && <span className="soft">{countText}</span>}
                        <Icon name="down" size="compact" className="lucy-chevron" />
                      </span>
                    </button>
                  </li>
                );
              })}
              {short.length < cards.length && (
                <li>
                  <button type="button" className="lucy-milestone-more" onClick={toggleAll}>
                    and {countOf(cards.length - short.length, 'more step')}
                  </button>
                </li>
              )}
            </ol>
          )}
      </div>
    </section>
  );
}

const TIER_WORDS: Record<Permission['tier'], string> = {
  compute: 'Lucy wants to use your computer for this',
  save: 'Lucy wants to save something',
  play: 'Lucy wants to change what’s playing',
};

/** Lucy asking before it does something. The exact operation and what it would act on are spelled
 * out, and nothing happens until someone answers. */
export function PermissionCard({ permission, onDecide }: { permission: Permission; onDecide: (id: string, decision: 'allow' | 'deny') => Promise<void> }) {
  const args = Object.entries(permission.arguments ?? {}).filter(([, value]) => value !== undefined);
  const headingId = useId();
  const moving = useSyncExternalStore(onFeelChange, () => feelOn('motion'), () => false);
  // asked while this page was open: only then does the answer draw its tick and settle in
  const askedHere = useRef(permission.status === 'pending');
  if (moving && permission.status !== 'pending') {
    // With the feel's motion on, an answered request settles into a one-line receipt: what was
    // asked and what you said, with what it would have acted on one press away. Nothing is lost;
    // with the motion off the full card stays, as before.
    const allowed = permission.status === 'allowed';
    const here = askedHere.current;
    return (
      <article className={`lucy-permission is-${permission.status} is-receipt`} aria-labelledby={headingId} data-arrive={here || undefined}>
        <p id={headingId} className="lucy-receipt">
          {allowed ? (
            <span className="lucy-receipt-said">
              <svg className="lucy-receipt-tick" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path className={here ? 'feel-tick' : undefined} pathLength={1} d="M5 12.5l4.5 4.5L19 7.5" />
              </svg>
              You allowed this
            </span>
          ) : <Status kind="unavailable">You said not now</Status>}
          <span className="lucy-receipt-what" dir="auto">{permission.text || `${humanize(permission.operation)}?`}</span>
        </p>
        {args.length > 0 && (
          <details className="lucy-card-details">
            <summary>What it was for</summary>
            <dl className="lucy-facts">
              {args.map(([name, value]) => <div key={name}><dt>{humanize(name)}</dt><dd dir="auto">{valueWords(value)}</dd></div>)}
            </dl>
          </details>
        )}
      </article>
    );
  }
  return (
    <article className={`lucy-permission is-${permission.status}`} aria-labelledby={headingId} data-arrive>
      <h4 id={headingId}>{TIER_WORDS[permission.tier] ?? 'Lucy is asking first'}</h4>
      <p dir="auto">{permission.text || `${humanize(permission.operation)}?`}</p>
      {args.length > 0 && (
        <dl className="lucy-facts">
          {args.map(([name, value]) => <div key={name}><dt>{humanize(name)}</dt><dd dir="auto">{valueWords(value)}</dd></div>)}
        </dl>
      )}
      {permission.status === 'pending' ? (
        <div className="row wrap">
          <Action className="primary" working="Allowing…" run={() => onDecide(permission.id, 'allow')}>Allow</Action>
          <Action working="Saying no…" run={() => onDecide(permission.id, 'deny')}>Not now</Action>
        </div>
      ) : (
        <p className="hint">{permission.status === 'allowed' ? <Status kind="ready">You allowed this</Status> : <Status kind="unavailable">You said not now</Status>}</p>
      )}
    </article>
  );
}
