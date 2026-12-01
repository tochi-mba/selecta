import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { EMPTY_VIEW, type LucyView } from '../lucy/reducer';
import type { ChatAction, Message } from '../lucy/types';
import type { ActionHandlers } from './LucyActionCard';
import { Transcript } from './LucyTranscript';

const conversation = {
  id: 'cv_1', title: 'Test', scope: {}, proposal_id: null, parent_id: null, branched_from: null,
  archived: false, created_at: '', updated_at: '', last_user_text: null,
};

const message = (id: string, seq: number, role: Message['role'], turn: string, content: string): Message => ({
  id, seq, role, turn, run: null, content, status: 'complete', revision: null, meta: {}, created_at: '',
});

const ask: ChatAction = {
  id: 'act_1', kind: 'mix.apply', status: 'pending', title: 'Cut the old songs after this one', summary: '',
  preview: { before: 82, after: 61, removed: 21 }, options: [{ id: 'apply', label: 'Apply', primary: true }],
  result: null, undo: { available: false }, error: null, run_on_page: null,
  conversation_id: 'cv_1', turn_id: 'turn_1', created_at: 100, updated_at: 100,
};

const VIEW: LucyView = {
  ...EMPTY_VIEW,
  conversation,
  loaded: true,
  messages: [
    message('m1', 1, 'user', 'turn_1', 'Cut the old songs after this one'),
    message('m2', 2, 'assistant', 'turn_1', 'Here is the change.'),
    message('m3', 3, 'user', 'turn_2', 'Thanks'),
  ],
  actions: [ask],
};

const handlers: ActionHandlers = { player: null, onUpdate: vi.fn() };
const common = { still: true, pending: null, empty: null, canBranch: false, onBranch: async () => {}, onRetry: async () => {}, onDecide: async () => {} };

afterEach(() => setFlags(null));

describe('action cards in the conversation', () => {
  it('sit right after Lucy’s answer to the turn that asked for them', () => {
    render(<Transcript {...common} view={VIEW} actions={handlers} />);
    const items = Array.from(document.querySelectorAll('.lucy-log > li'));
    const at = items.findIndex((item) => item.classList.contains('lucy-log-action'));
    expect(items[at - 1]).toHaveTextContent('Here is the change.');
    expect(items[at + 1]).toHaveTextContent('Thanks');
    expect(screen.getByRole('article', { name: 'Cut the old songs after this one' })).toBeInTheDocument();
  });

  it('wait after the question while Lucy has not answered yet', () => {
    render(<Transcript {...common} view={{ ...VIEW, messages: [VIEW.messages[0]] }} actions={handlers} />);
    const items = Array.from(document.querySelectorAll('.lucy-log > li'));
    expect(items.map((item) => item.className.includes('lucy-log-action'))).toEqual([false, true]);
  });

  it('flag off: the conversation is exactly today’s, with no card', () => {
    setFlags({ 'lucy.actions': false });
    // React's own ids differ between two renders; everything else must match
    const bare = (html: string) => html.replace(/(id|aria-labelledby|aria-controls|aria-describedby)="[^"]*"/g, '$1=""');
    const { container: off } = render(<Transcript {...common} view={VIEW} actions={handlers} />);
    const { container: before } = render(<Transcript {...common} view={{ ...VIEW, actions: [] }} />);
    expect(off.querySelector('.lucy-action')).toBeNull();
    expect(bare(off.innerHTML)).toBe(bare(before.innerHTML));
  });

  it('a page that offers no handlers (Local Lucy) draws no card', () => {
    render(<Transcript {...common} view={VIEW} />);
    expect(document.querySelector('.lucy-action')).toBeNull();
  });
});
