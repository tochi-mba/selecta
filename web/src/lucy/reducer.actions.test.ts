import { describe, expect, it } from 'vitest';
import { EMPTY_VIEW, reduce, summarize, type LucyView } from './reducer';
import type { ChatAction, LucyEvent, Snapshot } from './types';

const conversation = {
  id: 'cv_1', title: 'Test', scope: {}, proposal_id: null, parent_id: null, branched_from: null,
  archived: false, created_at: '', updated_at: '', last_user_text: null,
};

function action(id: string, overrides: Partial<ChatAction> = {}): ChatAction {
  return {
    id, kind: 'mix.apply', status: 'pending', title: `Action ${id}`, summary: '', preview: null,
    options: [{ id: 'apply', label: 'Apply', primary: true }], result: null, undo: { available: false }, error: null,
    run_on_page: null, conversation_id: 'cv_1', turn_id: 'turn_1', created_at: 100, updated_at: 100, ...overrides,
  };
}

function snapshot(actions?: ChatAction[], cursor = 0): Snapshot {
  return {
    conversation, messages: [], proposal: null, run: null, permissions: [], cards: [], cursor, event_schema: 1,
    ...(actions ? { actions } : {}),
  } as Snapshot;
}

let nextId = 1;
function event(type: string, payload: Record<string, unknown>): LucyEvent {
  return { id: nextId++, v: 1, type, conversation: 'cv_1', turn: 'turn_1', run: 'run_1', plan: null, step: null, payload, at: '' } as LucyEvent;
}

function start(actions?: ChatAction[]): LucyView {
  nextId = 1;
  return reduce(EMPTY_VIEW, { type: 'snapshot', snapshot: snapshot(actions) });
}

describe('Lucy’s actions in the view', () => {
  it('the conversation snapshot seeds them, oldest first; an older server sends none', () => {
    expect(start().actions).toEqual([]);
    const view = start([action('b', { created_at: 200 }), action('a', { created_at: 100 })]);
    expect(view.actions.map((one) => one.id)).toEqual(['a', 'b']);
  });

  it('the snapshot says which kinds this member may not act on; anything else is dropped', () => {
    expect(start().actionsReadOnly).toEqual({});
    const given = { ...snapshot(), actions_read_only: { 'mix.apply': 'Saving is turned off in Lucy’s settings.', 'room.end': 7 } } as unknown as Snapshot;
    const view = reduce(EMPTY_VIEW, { type: 'snapshot', snapshot: given });
    expect(view.actionsReadOnly).toEqual({ 'mix.apply': 'Saving is turned off in Lucy’s settings.' });
  });

  it('action.proposed adds one and action.updated changes it in place, by id', () => {
    let view = start();
    view = reduce(view, { type: 'events', events: [event('action.proposed', { action: action('a') })] });
    expect(view.actions).toHaveLength(1);
    view = reduce(view, { type: 'events', events: [event('action.updated', { action: action('a', { status: 'applied', updated_at: 110, result: { message: 'Done.' } }) })] });
    expect(view.actions).toHaveLength(1);
    expect(view.actions[0]).toMatchObject({ id: 'a', status: 'applied', result: { message: 'Done.' } });
    view = reduce(view, { type: 'events', events: [event('action.proposed', { action: action('b', { created_at: 120, updated_at: 120 }) })] });
    expect(view.actions.map((one) => `${one.id}:${one.status}`)).toEqual(['a:applied', 'b:pending']);
  });

  it('a late or repeated older copy never takes a card back', () => {
    let view = start([action('a', { status: 'applied', updated_at: 150 })]);
    view = reduce(view, { type: 'events', events: [event('action.updated', { action: action('a', { status: 'applying', updated_at: 140 }) })] });
    expect(view.actions[0].status).toBe('applied');
  });

  it('reads an action given as the payload itself, and ignores one that is not an action', () => {
    let view = start();
    view = reduce(view, { type: 'events', events: [event('action.proposed', action('a') as unknown as Record<string, unknown>)] });
    view = reduce(view, { type: 'events', events: [event('action.updated', { action: { title: 'no id' } })] });
    expect(view.actions.map((one) => one.id)).toEqual(['a']);
  });

  it('a reply on this page moves the card on before its event, and the event then agrees', () => {
    let view = start([action('a')]);
    view = reduce(view, { type: 'action', action: action('a', { status: 'applied', updated_at: 101 }) });
    expect(view.actions[0].status).toBe('applied');
    view = reduce(view, { type: 'events', events: [event('action.updated', { action: action('a', { status: 'applied', updated_at: 101 }) })] });
    expect(view.actions).toHaveLength(1);
  });

  it('a fresh snapshot of the same conversation keeps a newer copy this page already holds', () => {
    let view = start([action('a')]);
    view = reduce(view, { type: 'action', action: action('a', { status: 'applied', updated_at: 130 }) });
    view = reduce(view, { type: 'snapshot', snapshot: snapshot([action('a', { status: 'applying', updated_at: 120 })]) });
    expect(view.actions[0].status).toBe('applied');
    // another conversation starts from its own snapshot alone
    view = reduce(view, { type: 'snapshot', snapshot: { ...snapshot([]), conversation: { ...conversation, id: 'cv_2' } } });
    expect(view.actions).toEqual([]);
  });

  it('a screen reader hears what Lucy asks', () => {
    expect(summarize([event('action.proposed', { action: action('a', { title: 'Cut the old songs' }) })])).toContain('Lucy asks: Cut the old songs');
  });
});
