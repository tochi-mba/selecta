import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { ActivityCard, PlanGroupView } from '../views/LucyCards';
import recorded from './fixtures/planPathEvents.json' with { type: 'json' };
import { cardKey, EMPTY_VIEW, reduce, summarize, type LucyView } from './reducer';
import type { Card, LucyEvent, Snapshot } from './types';

// Cloud Lucy writes plans by default (ADR-0490). `fixtures/planPathEvents.json` is two real turns
// on that path, recorded from the server's own events route by tests/test_lucy_cloud_plans.py
// (which fails if a turn stops writing them). The first plan's second step does not work, so its
// third is skipped. The second turn's first plan could not be followed, so nothing of it ran; its
// second plan searches, picks and proposes a mix.

const events = recorded as unknown as LucyEvent[];

const conversation = {
  id: 'conversation-1', title: '', scope: {}, proposal_id: null, parent_id: null, branched_from: null,
  archived: false, created_at: '', updated_at: '', last_user_text: null,
};

function start(): LucyView {
  const snapshot = { conversation, messages: [], proposal: null, run: null, permissions: [], cards: [], cursor: 0, event_schema: 1 } as unknown as Snapshot;
  return reduce(EMPTY_VIEW, { type: 'snapshot', snapshot });
}

const fold = (list: LucyEvent[], from: LucyView = start()) => reduce(from, { type: 'events', events: list });
const cardsOf = (view: LucyView, plan: string): Card[] => view.plans[plan].steps.map((key) => view.cards[key]);
const said = (card: Card) => [card.title, card.error ?? '', card.skipped_because ?? '', ...card.notices];

/** What a sentence written for the model can hold, and a card a person reads never does: an
 * operation's name, a stored result, or the name of a step or a field. */
const FOR_THE_MODEL = /\b[a-z][A-Za-z]*\.[a-zA-Z]+\b|\$\w|never_play|'afro'|'gone'|Unknown (field|operation)|Could not read this plan/;
/** The same for a whole card's text, where sentences run together: an operation by its own name. */
const ON_THE_PAGE = /\b(tracks|mixSongs|mix|mixes|proposals|plans|account)\.\w+|\$\w|never_play|'afro'|'gone'|Unknown (field|operation)|Could not read this plan/;

describe('a recorded conversation on the plan path', () => {
  it('holds every kind of event the plan path writes', () => {
    const kinds = new Set(events.map((event) => event.type));
    for (const kind of ['plan.started', 'step.queued', 'step.started', 'step.completed', 'step.failed', 'step.skipped', 'plan.completed', 'proposal.revision', 'message.completed']) {
      expect(kinds.has(kind), kind).toBe(true);
    }
    const ended = events.filter((event) => event.type === 'plan.completed').map((event) => [event.payload?.ok, event.payload?.invalid]);
    expect(ended).toEqual([[false, false], [false, true], [true, false]]);
  });

  it('gives each plan its own group of cards, in the order the plans ran', () => {
    const view = fold(events);
    expect(view.planOrder).toEqual(['plan-1', 'plan-2', 'plan-3']);
    expect(cardsOf(view, 'plan-1').map((card) => [card.title, card.status])).toEqual([
      ['Searching your library', 'completed'], ['Filtering songs', 'failed'], ['Picking songs', 'skipped'],
    ]);
    expect(cardsOf(view, 'plan-2').map((card) => [card.title, card.status])).toEqual([['Working on songs', 'failed']]);
    expect(cardsOf(view, 'plan-3').map((card) => [card.title, card.status])).toEqual([
      ['Searching your library', 'completed'], ['Picking songs', 'completed'], ['Proposing a new mix', 'completed'],
    ]);
    expect(view.planOrder.map((plan) => [view.plans[plan].done, view.plans[plan].ok])).toEqual([[true, false], [true, false], [true, true]]);
    // each plan belongs to the turn that asked for it, so its cards sit under that message
    expect(view.planOrder.map((plan) => view.plans[plan].turn)).toEqual(['turn-1', 'turn-2', 'turn-2']);
  });

  it('says what went wrong, and why a step never ran, in words written for a person', () => {
    const view = fold(events);
    const [found, filtered, picked] = cardsOf(view, 'plan-1');
    expect(found.count).toBe(3);
    expect(filtered.error).toBe('SelectaDJ could not do this step the way Lucy asked for it.');
    expect(picked.skipped_because).toBe('an earlier step did not work');
    // a plan that could not be followed: its steps are listed, none ran, and each says so
    const [refused] = cardsOf(view, 'plan-2');
    expect(refused.error).toBe('SelectaDJ could not follow these steps as Lucy wrote them, so none of them ran.');
    expect(refused.attempt).toBe(1);
    const made = cardsOf(view, 'plan-3')[2];
    expect(made.notices).toEqual(['It is in the Your mix pane. Nothing is saved until you press Save.']);
    for (const card of Object.values(view.cards)) {
      for (const words of said(card)) expect(words, `${card.op}: ${words}`).not.toMatch(FOR_THE_MODEL);
      // failed/skipped cards keep family 'other'; completed steps with visuals use their real family
      if (card.status !== 'completed') expect(card.family).toBe('other');
      expect(card.returned ?? null).toBeNull();
    }
  });

  it('moves each card forward one event at a time and never back', () => {
    const at = (type: string, step: string, plan: string) => events.findIndex((event) => event.type === type && event.step === step && event.plan === plan);
    const upTo = (index: number) => fold(events.slice(0, index + 1));
    const listed = upTo(events.findIndex((event) => event.type === 'plan.started'));
    expect(cardsOf(listed, 'plan-1').map((card) => card.status)).toEqual(['queued', 'queued', 'queued']);
    expect(listed.plans['plan-1'].done).toBe(false);
    expect(upTo(at('step.started', 'all', 'plan-1')).cards[cardKey('plan-1', 'all')].status).toBe('running');
    expect(upTo(at('step.completed', 'all', 'plan-1')).cards[cardKey('plan-1', 'all')].status).toBe('completed');
    // the whole list again, as a reconnect replays it, changes nothing
    const once = fold(events);
    expect(fold(events, once)).toEqual(once);
    // and a card that has settled is not taken back by an older event arriving late
    const late = { ...events[at('step.started', 'all', 'plan-1')], id: events.length + 1 };
    expect(fold([late], once).cards[cardKey('plan-1', 'all')].status).toBe('completed');
  });

  it('shows the proposal the last plan made, the two answers and their follow-ups', () => {
    const view = fold(events);
    expect(view.proposal?.history.map((item) => [item.title, item.songs, item.current])).toEqual([['Afro night', 2, true]]);
    expect(view.proposal?.currentId).toBe(view.proposal?.history[0].id);
    expect(view.revisionTick).toBe(1);
    expect(view.messages.map((message) => [message.role, message.content])).toEqual([
      ['user', 'Only the afrobeats ones by Burna Boy'],
      // "Let me look." came beside a plan: a working note, never part of the reply
      ['assistant', 'I can\'t see genres, only titles, artists and albums.'],
      ['user', 'Make a mix with Burna Boy'],
      ['assistant', 'I proposed two by Burna Boy.'],
    ]);
    expect(view.messages[3].meta).toEqual({ followups: ['Make it shorter', 'Leave out the slowest songs'] });
    expect(view.run?.state).toBe('completed');
    expect(view.run?.steps).toBe(3);
    expect(view.notes).toEqual([]);
  });

  it('tells a screen reader what happened in a few words', () => {
    const heard = summarize(events, fold(events));
    expect(heard).toContain('4 steps finished');
    expect(heard).toContain('2 steps didn’t work');
    expect(heard).toContain('New proposal: revision 1');
    expect(heard).toContain('Lucy replied: I proposed two by Burna Boy');
  });
});

describe('the cards a person sees for a recorded plan', () => {
  const view = fold(events);
  const show = (plan: string) => render(<PlanGroupView group={view.plans[plan]} cards={cardsOf(view, plan)} still />);

  it('sums a plan up in a line, and opens to one card a step', async () => {
    const { container } = show('plan-1');
    expect(screen.getByText('1 of 3 steps done, 1 didn’t work · took under a second')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show all 3 steps' }));
    const cards = [...container.querySelectorAll('article.lucy-card')].map((card) => card.getAttribute('aria-label'));
    expect(cards).toEqual(['Searching your library: Done', 'Filtering songs: Didn’t work', 'Picking songs: Skipped']);
    expect(screen.getByText('3 results')).toBeInTheDocument();
    expect(screen.getAllByText('SelectaDJ could not do this step the way Lucy asked for it.').length).toBeGreaterThan(0);
    expect(screen.getByText('Skipped because an earlier step did not work')).toBeInTheDocument();
    // nothing a model was told, no operation's own name, and no count the card was never given
    expect(container.textContent).not.toMatch(ON_THE_PAGE);
    expect(container.textContent).not.toMatch(/tracks|Matches: unknown|length unknown|No details|Showing \d+ of/i);
  });

  it('opens directly to a clicked milestone step with real songs and lets each card collapse', async () => {
    const { container } = show('plan-3');
    // collapsed milestone shows inline search query pill so search steps are distinguishable
    expect(screen.getByText('Burna Boy')).toBeInTheDocument();
    const firstRow = container.querySelector<HTMLButtonElement>('.lucy-milestone-btn');
    expect(firstRow).not.toBeNull();
    await userEvent.click(firstRow!);
    // clicking opens the plan straight to the clicked search step's expanded results
    const toggles = [...container.querySelectorAll<HTMLButtonElement>('.lucy-card-toggle')];
    expect(toggles[0]).toHaveAttribute('aria-expanded', 'true');
    expect(toggles[1]).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByText('Anybody')).toBeInTheDocument();
    await userEvent.click(toggles[0]);
    expect(toggles[0]).toHaveAttribute('aria-expanded', 'false');
    expect(container.textContent).not.toMatch(ON_THE_PAGE);
  });

  it('says plainly that a plan which could not be followed ran nothing', async () => {
    const { container } = show('plan-2');
    expect(screen.getByText('0 of 1 step done, 1 didn’t work · took under a second')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show all 1 step' }));
    const card = screen.getByRole('article', { name: 'Working on songs: Didn’t work' });
    expect(within(card).getAllByText('SelectaDJ could not follow these steps as Lucy wrote them, so none of them ran.').length).toBeGreaterThan(0);
    expect(container.textContent).not.toMatch(ON_THE_PAGE);
  });

  it('keeps a step’s own name out of sight while the card has a title, and says a reason once', async () => {
    const card: Card = { plan: 'p', step: 's', run: 'r', turn: 't', op: 'tracks.pick', family: 'other', title: 'Picking songs', status: 'skipped', attempt: 1, notices: [], visual: {}, skipped_because: 'Skipped because step ‘a’ failed.' };
    const { container, rerender } = render(<ActivityCard card={card} still />);
    // a reason that arrives as its own sentence (the desktop's) is not said twice
    expect(screen.getAllByText('Skipped because step ‘a’ failed.').length).toBe(1);
    expect(container.textContent).not.toMatch(/Skipped because Skipped because/i);
    expect(container.textContent).not.toMatch(/Tracks\.pick/i);
    expect(within(container).queryByText('Step')).toBeNull();
    // with no title, the step's name is the only one the card has, so it is shown
    rerender(<ActivityCard card={{ ...card, title: '', op: 'search_songs', status: 'completed', skipped_because: null }} still />);
    expect(screen.getByRole('article', { name: 'Search songs: Done' })).toBeInTheDocument();
    expect(within(container).getByText('Step')).toBeInTheDocument();
  });

  it('shows the proposal step with where the proposal is and that nothing is saved', async () => {
    const { container } = show('plan-3');
    expect(screen.getByText('3 of 3 steps done · took under a second')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show all 3 steps' }));
    const card = screen.getByRole('article', { name: 'Proposing a new mix: Done' });
    expect(within(card).getByText('It is in the Your mix pane. Nothing is saved until you press Save.')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/0 songs|length unknown|Tell them|proposals/);
  });
});
