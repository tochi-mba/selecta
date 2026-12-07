// The customer's Stripe section says, in one line, when the plan prices the site shows are not the
// built-in ones or could not be read from Stripe (flag billing.live_prices), so a change made in
// Stripe is noticed by staff. With nothing to notice the line is not drawn at all.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AdminFetch, Me } from './adminApi';
import { ConsoleContext } from './safety';
import { StripeLive } from './StripeLive';

const ME = { user_id: 'me', roles: [], permissions: [], session: { id: 's', expires_at: 0 }, role_matrix: {} } as unknown as Me;
const LIVE = { connected: true, version: 'v1', customers: [], subscriptions: [], invoices: [], cards: [] };

function show(answer: unknown) {
  const asked: string[] = [];
  const api = (async (path: string) => { asked.push(path); return answer; }) as AdminFetch;
  const ctx = {
    api, me: ME, can: () => true, changesUntil: null, makeChanges: async () => undefined, stopChanges: async () => undefined,
    needs: () => '', spec: () => undefined, toast: () => undefined, ask: () => undefined,
  };
  render(<ConsoleContext.Provider value={ctx}><StripeLive userId="u1" email="listener@example.test" /></ConsoleContext.Provider>);
  return asked;
}

describe('the plan prices line in the customer’s Stripe section', () => {
  it('says what the service found, in its words', async () => {
    const note = 'The site is showing the built-in plan prices, not Stripe\'s: Premium monthly (price_1) is archived in Stripe, so Checkout would fail on it.';
    const asked = show({ ...LIVE, price_note: note });
    expect(await screen.findByTestId('stripe-price-note')).toHaveTextContent(`Plan prices ${note}`);
    expect(asked).toEqual(['/admin/customers/u1/stripe']);
  });

  it.each([[null], [undefined], ['']])('is not drawn when there is nothing to notice (%s)', async (note) => {
    show({ ...LIVE, price_note: note });
    expect(await screen.findByText('No subscription in Stripe.')).toBeInTheDocument();
    expect(screen.queryByTestId('stripe-price-note')).toBeNull();
    expect(document.body.textContent).not.toMatch(/Plan prices/);
  });
});

// T-20261206-c991: the portal link works once, so a copy the browser refuses shows the link
describe('Copy a billing portal link', () => {
  afterEach(() => { vi.restoreAllMocks(); Reflect.deleteProperty(navigator, 'clipboard'); });

  async function press(clipboard: { writeText: (text: string) => Promise<void> } | undefined) {
    if (clipboard) Object.defineProperty(navigator, 'clipboard', { value: clipboard, configurable: true });
    const said: { text: string; tone?: string }[] = [];
    const api = (async (path: string) => (path.endsWith('/portal-link') ? { url: 'https://billing.example.test/p/once' } : LIVE)) as AdminFetch;
    const ctx = {
      api, me: ME, can: () => true, changesUntil: Date.now() / 1000 + 600, makeChanges: async () => undefined, stopChanges: async () => undefined,
      needs: () => '', spec: () => undefined, toast: (one: { text: string; tone?: string }) => { said.push(one); }, ask: () => undefined,
    };
    render(<ConsoleContext.Provider value={ctx}><StripeLive userId="u1" email="listener@example.test" /></ConsoleContext.Provider>);
    const button = await screen.findByRole('button', { name: 'Copy a billing portal link' });
    const later = Date.now() + 1000;
    vi.spyOn(Date, 'now').mockReturnValue(later);
    fireEvent.click(button);
    await waitFor(() => expect(said).toHaveLength(1));
    return said[0];
  }

  it('says the link is on the clipboard when it was copied', async () => {
    const writeText = vi.fn(async () => undefined);
    const said = await press({ writeText });
    expect(writeText).toHaveBeenCalledWith('https://billing.example.test/p/once');
    expect(said).toMatchObject({ tone: 'ok', text: expect.stringContaining('on your clipboard') });
  });

  it('shows the link itself when the browser will not copy it', async () => {
    const said = await press({ writeText: async () => { throw new DOMException('denied', 'NotAllowedError'); } });
    expect(said.tone).toBe('bad');
    expect(said.text).toContain('https://billing.example.test/p/once');
    expect(said.text).not.toContain('on your clipboard');
  });
});
