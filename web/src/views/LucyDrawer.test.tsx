import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { EMPTY_VIEW, type LucyView } from '../lucy/reducer';
import { LucyDrawer } from './LucyDrawer';

let view: LucyView = EMPTY_VIEW;

vi.mock('../lucy/LucyHost', () => ({
  useLucyHost: () => ({
    available: true, mode: 'drawer', view, revision: null, running: false, sending: false, sendError: '', mood: 'idle',
    status: null, conversationId: 'cv_1', pageContext: null, detachedContext: false, player: null, draft: '',
    setDraft: () => {}, setComposing: () => {}, send: async () => {}, stop: async () => {}, older: async () => {},
    startNew: () => {}, openBooth: () => {}, openFullView: () => {}, close: () => {}, detachContext: () => {},
    adoptAction: () => {}, refreshMix: async () => {},
  }),
}));

function phone(matches: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: matches && query.includes('max-width'), media: query, addEventListener: () => {}, removeEventListener: () => {},
  }));
}

const talked: LucyView = {
  ...EMPTY_VIEW,
  loaded: true,
  messages: [{ id: 'm1', seq: 1, role: 'assistant', turn: 'turn_1', run: null, content: 'Here you go.', status: 'complete', revision: null, meta: {}, created_at: '' }],
};

beforeEach(() => setFlags({ 'lucy.character': true }));
afterEach(() => {
  setFlags(null);
  vi.unstubAllGlobals();
  view = EMPTY_VIEW;
});

// to-do T-20261201-4e46: on a phone the sheet's header gives the chat its room
describe('the Lucy drawer’s header', () => {
  it('on a phone, once the talk has begun, shows no face, and the tools stay', () => {
    phone(true);
    view = talked;
    render(<LucyDrawer />);
    expect(document.querySelector('.lucy-drawer-identity .lucy-face')).toBeNull();
    expect(screen.getByRole('button', { name: 'Full view' })).toBeInTheDocument();
    expect(screen.getByText(/./, { selector: '.lucy-drawer-status' })).toBeInTheDocument();
  });

  it('on a phone before anyone has spoken, the face is the small one', () => {
    phone(true);
    view = { ...EMPTY_VIEW, loaded: true };
    render(<LucyDrawer />);
    expect(document.querySelector('.lucy-drawer-identity .lucy-face')).toHaveClass('lucy-face-pill');
  });

  it('on a wide screen the face stays, at its card size', () => {
    phone(false);
    view = talked;
    render(<LucyDrawer />);
    expect(document.querySelector('.lucy-drawer-identity .lucy-face')).toHaveClass('lucy-face-card');
  });
});
