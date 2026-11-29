import { describe, expect, it } from 'vitest';
import { formatPence, perDayPence, perDayWords, PLAN_ORDER, PLAN_PRICES, planPrices } from './prices';

// The app's tsconfig has no Node types, so the catalogue is read through Node's own loader, as the
// stylesheet checks do. Vitest runs from web/.
type Fs = { readFileSync(path: string, encoding: 'utf8'): string };
const node = (globalThis as unknown as { process: { cwd(): string; getBuiltinModule(id: string): unknown } }).process;
const read = (path: string) => (node.getBuiltinModule('node:fs') as Fs).readFileSync(`${node.cwd()}/../${path}`, 'utf8');

/** The pence amounts of one plan in `STRIPE_TEST_CATALOG` (setup_cloud_catalog.py). */
function catalogue(plan: string): { month: number; year: number } {
  const source = read('setup_cloud_catalog.py');
  const block = source.slice(source.indexOf('STRIPE_TEST_CATALOG = {'), source.indexOf('STRIPE_BUSINESS_TEST_CATALOG'));
  const found = new RegExp(`"${plan}": \\{[\\s\\S]*?"prices": \\{"month": (\\d+), "year": (\\d+)\\}`).exec(block);
  expect(found, `${plan} is in STRIPE_TEST_CATALOG`).not.toBeNull();
  return { month: Number(found![1]), year: Number(found![2]) };
}

describe('the built-in plan prices, drawn at once and kept when Stripe cannot be read', () => {
  it('prints other amounts the same way, and never prices Free', () => {
    const live = planPrices({ standard: { month: 799, year: 6900 }, premium: { month: 1500, year: 12050 } });
    expect(live.standard).toMatchObject({ id: 'standard', name: 'Standard', monthPence: 799, yearPence: 6900, month: '£7.99 / month', year: '£69 / year' });
    expect(live.premium).toMatchObject({ month: '£15 / month', year: '£120.50 / year' });
    expect(live.free).toBe(PLAN_PRICES.free);
    expect(perDayWords(live.standard)).toBe('about 26p a day');
  });

  it('match the Stripe catalogue the set-up script creates', () => {
    expect({ month: PLAN_PRICES.standard.monthPence, year: PLAN_PRICES.standard.yearPence }).toEqual(catalogue('standard'));
    expect({ month: PLAN_PRICES.premium.monthPence, year: PLAN_PRICES.premium.yearPence }).toEqual(catalogue('premium'));
    expect(PLAN_PRICES.free).toMatchObject({ monthPence: 0, yearPence: 0 });
  });

  it('are printed the way the plan cards and the landing page say them', () => {
    expect(PLAN_PRICES.standard).toMatchObject({ name: 'Standard', month: '£6.99 / month', year: '£59 / year' });
    expect(PLAN_PRICES.premium).toMatchObject({ name: 'Premium', month: '£12.99 / month', year: '£109 / year' });
    expect(PLAN_ORDER).toEqual(['free', 'standard', 'premium']);
  });

  it('writes pence as money', () => {
    expect(formatPence(699)).toBe('£6.99');
    expect(formatPence(5900)).toBe('£59');
    expect(formatPence(23)).toBe('23p');
    expect(formatPence(0)).toBe('£0');
    expect(formatPence(100)).toBe('£1');
  });

  it('works the per-day figure out from the monthly price over a year, and never for Free', () => {
    expect(perDayPence(PLAN_PRICES.standard)).toBe(Math.round((699 * 12) / 365));
    expect(perDayWords(PLAN_PRICES.standard)).toBe('about 23p a day');
    expect(perDayWords(PLAN_PRICES.premium)).toBe('about 43p a day');
    expect(perDayWords(PLAN_PRICES.free)).toBeNull();
  });

  it('never offers a yearly price that costs more than twelve months', () => {
    for (const id of ['standard', 'premium'] as const) expect(PLAN_PRICES[id].yearPence).toBeLessThan(PLAN_PRICES[id].monthPence * 12);
  });
});
