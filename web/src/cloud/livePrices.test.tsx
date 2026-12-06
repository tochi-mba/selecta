import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { addonsAt, askLivePrices, BUILT_IN_PRICES, extraPence, readPriceList, setLivePrices, usePriceList } from './livePrices';
import { PLAN_PRICES } from './prices';
import { setLandingFlags } from './welcome/landingFlags';

// The plan prices Stripe has now (flag billing.live_prices): asked once, only with the flag on,
// swapped in only when they differ, and never shown from an answer that is not a whole price
// list read from Stripe in pounds.

const LIVE = {
  source: 'stripe',
  currency: 'gbp',
  prices_include_vat: true,
  plans: [
    { id: 'free', name: 'Free', month: 0, year: 0 },
    { id: 'standard', name: 'Standard', month: 799, year: 6900 },
    { id: 'premium', name: 'Premium', month: 1499, year: 12900 },
  ],
};
const SAME = { ...LIVE, prices_include_vat: false, plans: [LIVE.plans[0], { id: 'standard', name: 'Standard', month: 699, year: 5900 }, { id: 'premium', name: 'Premium', month: 1299, year: 10900 }] };
const answering = (body: unknown, ok = true) => vi.fn(async (_url: string, _init?: RequestInit) => ({ ok, json: async () => body }) as Response);

function Shown() {
  const { prices, includeVat, source } = usePriceList();
  return <p data-testid="shown">{prices.standard.month} | {prices.premium.year} | {includeVat ? 'vat' : 'no vat'} | {source}</p>;
}
const shown = () => screen.getByTestId('shown').textContent;
const BUILT_IN = '£6.99 / month | £109 / year | no vat | catalogue';

afterEach(() => {
  setLivePrices(null);
  setLandingFlags(null);
  setFlags(null);
  vi.unstubAllGlobals();
});

describe('reading the service’s answer', () => {
  it('takes a whole price list read from Stripe, printed the way the built-in one is', () => {
    const list = readPriceList(LIVE)!;
    expect(list.source).toBe('stripe');
    expect(list.includeVat).toBe(true);
    expect(list.prices.standard).toMatchObject({ name: 'Standard', monthPence: 799, yearPence: 6900, month: '£7.99 / month', year: '£69 / year' });
    expect(list.prices.premium).toMatchObject({ monthPence: 1499, yearPence: 12900, month: '£14.99 / month', year: '£129 / year' });
    expect(list.prices.free).toBe(PLAN_PRICES.free);
  });

  it('is the built-in list itself when Stripe says the same and claims no VAT, so nothing repaints', () => {
    expect(readPriceList(SAME)).toBe(BUILT_IN_PRICES);
    // the same amounts with VAT included is news: the line may now be said
    const withVat = readPriceList({ ...SAME, prices_include_vat: true })!;
    expect(withVat.includeVat).toBe(true);
    expect(withVat.prices).toBe(PLAN_PRICES);
  });

  it.each([
    ['the built-in catalogue', { ...LIVE, source: 'catalogue' }],
    ['another currency', { ...LIVE, currency: 'usd' }],
    ['a plan left out', { ...LIVE, plans: LIVE.plans.slice(0, 2) }],
    ['an amount that is not whole pence', { ...LIVE, plans: [LIVE.plans[0], { id: 'standard', month: 7.99, year: 6900 }, LIVE.plans[2]] }],
    ['a free or negative paid price', { ...LIVE, plans: [LIVE.plans[0], LIVE.plans[1], { id: 'premium', month: 0, year: -1 }] }],
    ['an amount sent as words', { ...LIVE, plans: [LIVE.plans[0], LIVE.plans[1], { id: 'premium', month: '1499', year: 12900 }] }],
    ['nothing', null],
    ['something that is not a list', 'prices'],
  ])('shows nothing from %s', (_name, said) => {
    expect(readPriceList(said)).toBeNull();
  });

  it('only says VAT is included when the service says exactly true', () => {
    expect(readPriceList({ ...LIVE, prices_include_vat: 'yes' })!.includeVat).toBe(false);
    expect(readPriceList({ ...LIVE, prices_include_vat: undefined })!.includeVat).toBe(false);
  });
});

describe('the add-on, pass and pack amounts (T-20261130-f0dc)', () => {
  it('keeps only known extras with a whole amount that differs from the built-in one', () => {
    const list = readPriceList({ ...SAME, extras: { party_pass: 599, 'storage_100.month': 499, 'pack.boost': 3.5, unknown: 100 } });
    expect(list?.extras).toEqual({ party_pass: 599 });
    expect(extraPence(list!, 'party_pass')).toBe(599);
    expect(extraPence(list!, 'pack.boost')).toBe(399);
    expect(addonsAt(list!)[0]).toMatchObject({ id: 'storage_100', monthPence: 499, yearPence: 4900 });
  });

  it('is still the built-in list when Stripe has every built-in amount', () => {
    expect(readPriceList({ ...SAME, extras: { party_pass: 499 } })).toBe(BUILT_IN_PRICES);
    expect(extraPence(BUILT_IN_PRICES, 'storage_500.year')).toBe(17900);
  });
});

describe('asking the service', () => {
  it('asks once per page load, without a sign-in, and never rejects', async () => {
    const get = answering(LIVE);
    await Promise.all([askLivePrices(get as unknown as typeof fetch), askLivePrices(get as unknown as typeof fetch)]);
    await askLivePrices(get as unknown as typeof fetch);
    expect(get).toHaveBeenCalledTimes(1);
    expect(String(get.mock.calls[0][0])).toMatch(/\/api\/billing\/prices$/);
    const init = get.mock.calls[0][1] as RequestInit;
    expect(init.headers).toBeUndefined();
    expect(init.credentials).toBeUndefined();
  });

  it.each([
    ['answers with an error', () => answering(LIVE, false)],
    ['cannot be reached', () => vi.fn(async () => { throw new Error('offline'); })],
    ['says the flag is off', () => answering({ code: 'flag_off' }, false)],
  ])('keeps the built-in prices when the service %s', async (_name, make) => {
    setLandingFlags({ 'billing.live_prices': true });
    render(<Shown />);
    await askLivePrices(make() as unknown as typeof fetch);
    expect(shown()).toBe(BUILT_IN);
  });
});

describe('the prices a page draws', () => {
  it('draws the built-in prices at once and swaps to the live ones when they arrive', async () => {
    let answer!: (response: Response) => void;
    const fetched = vi.fn((_url: string) => new Promise<Response>((resolve) => { answer = resolve; }));
    vi.stubGlobal('fetch', fetched);
    setLandingFlags({ 'billing.live_prices': true });
    render(<Shown />);
    expect(shown()).toBe(BUILT_IN);
    await waitFor(() => expect(fetched).toHaveBeenCalledTimes(1));
    answer({ ok: true, json: async () => LIVE } as Response);
    await waitFor(() => expect(shown()).toBe('£7.99 / month | £129 / year | vat | stripe'));
  });

  it('does not render again when Stripe has the built-in prices', async () => {
    vi.stubGlobal('fetch', answering(SAME));
    setLandingFlags({ 'billing.live_prices': true });
    let renders = 0;
    function Counted() { renders += 1; return <Shown />; }
    render(<Counted />);
    await askLivePrices();
    await Promise.resolve();
    expect(shown()).toBe(BUILT_IN);
    expect(renders).toBe(1);
  });

  it('asks nothing and shows the built-in prices while the flag is off', async () => {
    const fetched = answering(LIVE);
    vi.stubGlobal('fetch', fetched);
    setLandingFlags({ 'billing.live_prices': false });
    render(<Shown />);
    await Promise.resolve();
    expect(fetched).not.toHaveBeenCalled();
    expect(shown()).toBe(BUILT_IN);
  });

  it('asks nothing until the service has said the flag is on', async () => {
    const fetched = vi.fn((_url: string) => new Promise<Response>(() => undefined)); // /api/status never answers
    vi.stubGlobal('fetch', fetched);
    render(<Shown />);
    await Promise.resolve();
    expect(fetched.mock.calls.map((call) => String(call[0]))).toEqual([expect.stringMatching(/\/api\/status$/)]);
    expect(shown()).toBe(BUILT_IN);
  });

  it('goes back to the built-in prices when the account has the flag switched off', async () => {
    setLandingFlags({ 'billing.live_prices': true });
    setLivePrices(readPriceList(LIVE));
    render(<Shown />);
    expect(shown()).toBe('£7.99 / month | £129 / year | vat | stripe');
    setFlags({ 'billing.live_prices': false });
    await waitFor(() => expect(shown()).toBe(BUILT_IN));
  });
});
