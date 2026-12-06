import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { setLivePrices } from '../livePrices';
import { formatPence, PARTY_PASS, PLAN_PRICES_V3, STORAGE_ADDONS, yearlySavingPence } from '../prices';
import { Welcome } from '../Welcome';
import { LANDING_FLAGS, setLandingFlags, type LandingFlag } from './landingFlags';
import { bestYearlyPercent, perDayOver, withAddon, yearlySaving } from './sections';

const ALL = Object.fromEntries(LANDING_FLAGS.map((id) => [id, true])) as Record<LandingFlag, boolean>;
const open = (flags: Partial<Record<LandingFlag, boolean>>) => {
  setLandingFlags({ ...ALL, 'billing.live_prices': false, ...flags });
  return render(<Welcome problem={null} onSignIn={() => undefined} onSignUp={() => undefined} />);
};

describe('the dual-track plans: the saving is worked out from the real prices', () => {
  it('yearly against twelve monthly payments, for Plus and Pro, from prices.ts', () => {
    const plus = PLAN_PRICES_V3.standard;
    const pro = PLAN_PRICES_V3.premium;
    expect(yearlySaving(plus).pence).toBe(yearlySavingPence(plus.monthPence, plus.yearPence));
    expect(yearlySaving(plus).pence).toBe(plus.monthPence * 12 - plus.yearPence);
    expect(yearlySaving(pro).pence).toBe(pro.monthPence * 12 - pro.yearPence);
    expect(yearlySaving(plus).percent).toBeCloseTo(((plus.monthPence * 12 - plus.yearPence) / (plus.monthPence * 12)) * 100, 6);
    expect(yearlySaving(PLAN_PRICES_V3.free)).toEqual({ pence: 0, percent: 0 });
  });

  it('names the best saving rounded down, never up, and none when yearly saves nothing', () => {
    const best = Math.max(yearlySaving(PLAN_PRICES_V3.standard).percent, yearlySaving(PLAN_PRICES_V3.premium).percent);
    expect(bestYearlyPercent(PLAN_PRICES_V3)).toBe(Math.floor(best));
    expect(bestYearlyPercent(PLAN_PRICES_V3)).toBeLessThanOrEqual(best);
    const flat = { ...PLAN_PRICES_V3, standard: { ...PLAN_PRICES_V3.standard, yearPence: PLAN_PRICES_V3.standard.monthPence * 12 }, premium: { ...PLAN_PRICES_V3.premium, yearPence: PLAN_PRICES_V3.premium.monthPence * 12 } };
    expect(bestYearlyPercent(flat)).toBe(0);
  });

  it('per day is averaged over the period paid for, and a plan with an add-on is the two prices added', () => {
    expect(perDayOver(PLAN_PRICES_V3.standard.monthPence, 'month')).toBe(`about ${formatPence(Math.round((PLAN_PRICES_V3.standard.monthPence * 12) / 365))} a day`);
    expect(perDayOver(PLAN_PRICES_V3.standard.yearPence, 'year')).toBe(`about ${formatPence(Math.round(PLAN_PRICES_V3.standard.yearPence / 365))} a day`);
    expect(perDayOver(0, 'month')).toBeNull();
    const addon = STORAGE_ADDONS[1];
    expect(withAddon(PLAN_PRICES_V3.premium, addon.id, 'month').total).toBe(`${formatPence(PLAN_PRICES_V3.premium.monthPence + addon.monthPence)} a month`);
    expect(withAddon(PLAN_PRICES_V3.premium, addon.id, 'year').total).toBe(`${formatPence(PLAN_PRICES_V3.premium.yearPence + addon.yearPence)} a year`);
  });
});

describe('the dual-track plans on the landing page', () => {
  afterEach(() => {
    setLandingFlags(null);
    setLivePrices(null);
  });

  it('shows Free, Plus and Pro monthly first, and yearly with the saving from the real prices', () => {
    open({});
    const plans = within(screen.getByRole('region', { name: 'Plans' }));
    const cards = () => plans.getAllByRole('listitem').filter((item) => item.hasAttribute('data-plan'));
    expect(cards().map((card) => within(card).getByRole('heading', { level: 3 }).textContent)).toEqual(['Free', 'Plus', 'Pro']);
    const monthly = plans.getByRole('button', { name: 'Monthly' });
    const yearly = plans.getByRole('button', { name: /^Yearly/ });
    expect(monthly).toHaveAttribute('aria-pressed', 'true');
    expect(yearly).toHaveTextContent(`save up to ${bestYearlyPercent(PLAN_PRICES_V3)}%`);
    expect(cards()[1]).toHaveTextContent(PLAN_PRICES_V3.standard.month);
    expect(cards()[1]).toHaveTextContent(`or ${PLAN_PRICES_V3.standard.year}`);
    fireEvent.click(yearly);
    expect(yearly).toHaveAttribute('aria-pressed', 'true');
    expect(monthly).toHaveAttribute('aria-pressed', 'false');
    for (const [card, id] of [[cards()[1], 'standard'], [cards()[2], 'premium']] as const) {
      const price = PLAN_PRICES_V3[id];
      expect(within(card).getByText(price.year).tagName).toBe('B');
      expect(card).toHaveTextContent(`${formatPence(price.monthPence * 12 - price.yearPence)} less than paying monthly`);
    }
    expect(cards()[0]).toHaveTextContent('£0');
  });

  it('shows the storage add-on and the pass only with their own flags, from the prices in prices.ts', () => {
    const { unmount } = open({ 'cloud.welcome_storage_addons': false, 'cloud.welcome_party_pass': false });
    expect(screen.queryByRole('group', { name: 'Cloud storage, if you want it' })).toBeNull();
    expect(screen.queryByText(/Party Night Pass/)).toBeNull();
    unmount();
    open({});
    const addon = screen.getByRole('group', { name: 'Cloud storage, if you want it' });
    const sizes = within(addon).getAllByRole('radio');
    expect(sizes).toHaveLength(STORAGE_ADDONS.length);
    expect(sizes[0]).toBeChecked();
    fireEvent.click(sizes[2]);
    expect(sizes[2]).toBeChecked();
    expect(addon).toHaveTextContent(withAddon(PLAN_PRICES_V3.standard, STORAGE_ADDONS[2].id, 'month').total);
    expect(screen.getByRole('complementary', { name: `Party Night Pass, ${formatPence(PARTY_PASS.pence)} once` })).toHaveTextContent(`up to ${PARTY_PASS.guests} guests`);
  });

  it('shows the add-on and pass amounts Stripe has once the service read them (T-20261130-f0dc)', () => {
    setLivePrices({ prices: PLAN_PRICES_V3, includeVat: false, source: 'stripe', version: 3, extras: { party_pass: 599, 'storage_100.month': 549 } });
    open({ 'billing.live_prices': true });
    const addon = screen.getByRole('group', { name: 'Cloud storage, if you want it' });
    expect(addon).toHaveTextContent('£5.49 / month');
    expect(addon).toHaveTextContent(`${formatPence(STORAGE_ADDONS[1].monthPence)} / month`);
    expect(addon).toHaveTextContent(`comes to ${formatPence(PLAN_PRICES_V3.standard.monthPence + 549)} a month`);
    expect(screen.getByRole('complementary', { name: 'Party Night Pass, £5.99 once' })).toBeInTheDocument();
  });

  it('never shows a was price, a countdown or a percent-off line', () => {
    const { container } = open({});
    fireEvent.click(screen.getByRole('button', { name: /^Yearly/ }));
    const text = container.textContent ?? '';
    expect(text).not.toMatch(/\bwas £|% off|ends in|limited time|hurry|—/i);
  });

  it('with cloud.welcome_plans_dual off the earlier strip is shown, Standard and Premium', () => {
    open({ 'cloud.welcome_plans_dual': false });
    const plans = within(screen.getByRole('region', { name: 'Plans' }));
    expect(plans.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)).toEqual(['Free', 'Standard', 'Premium']);
    expect(plans.queryByRole('button', { name: 'Monthly' })).toBeNull();
  });
});
