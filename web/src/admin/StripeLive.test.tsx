// The customer's Stripe section says, in one line, when the plan prices the site shows are not the
// built-in ones or could not be read from Stripe (flag billing.live_prices), so a change made in
// Stripe is noticed by staff. With nothing to notice the line is not drawn at all.
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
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
