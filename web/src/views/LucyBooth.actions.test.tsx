import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { setLucyTransport } from '../lucy/client';
import { EMPTY_VIEW, type LucyView } from '../lucy/reducer';
import type { ChatAction } from '../lucy/types';
import { LucyBooth } from './LucyBooth';

const ask: ChatAction = {
  id: 'act_1', kind: 'mix.apply', status: 'pending', title: 'Lift the energy from the next song', summary: '',
  preview: null, options: [{ id: 'apply', label: 'Apply', primary: true }], result: null, undo: { available: false },
  error: null, run_on_page: null, conversation_id: 'cv_1', turn_id: 'turn_1', created_at: 100, updated_at: 100,
};

const view: LucyView = {
  ...EMPTY_VIEW,
  loaded: true,
  proposal: { id: 'p1', currentId: 'r1', history: [] },
  messages: [{ id: 'm1', seq: 1, role: 'assistant', turn: 'turn_1', run: null, content: 'Here you go.', status: 'complete', revision: null, meta: {}, created_at: '' }],
  actions: [ask],
};

vi.mock('../lucy/LucyHost', () => ({
  useLucyHost: () => ({
    available: true, mode: 'booth', view, revision: null, running: false, sending: false, sendError: '', mood: 'idle',
    pageContext: null, detachedContext: false, player: null, setComposing: () => {}, send: async () => {}, stop: async () => {},
    openDrawer: () => {}, openFullView: () => {}, close: () => {}, adoptAction: () => {},
  }),
}));

beforeEach(() => setLucyTransport({ request: (async () => ({})) as never, base: '/lucy-cloud', pollMs: 1000 }));
afterEach(() => {
  setLucyTransport(null);
  setFlags(null);
});

describe('Lucy’s actions in the Booth', () => {
  it('a waiting card is in the Booth, and holds the one lime button', () => {
    render(<LucyBooth />);
    expect(screen.getByRole('article', { name: 'Lift the energy from the next song' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Apply' })).toHaveClass('primary');
    expect(screen.getByRole('button', { name: /Review & apply proposal/ })).not.toHaveClass('primary');
  });

  it('flag off: no card, and the Booth is as it was', () => {
    setFlags({ 'lucy.actions': false, 'lucy.booth': true });
    render(<LucyBooth />);
    expect(screen.queryByRole('article')).toBeNull();
    expect(screen.getByRole('button', { name: /Review & apply proposal/ })).toHaveClass('primary');
  });
});
