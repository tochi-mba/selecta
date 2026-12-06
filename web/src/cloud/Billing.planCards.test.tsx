import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it } from 'vitest';
import { cloudAccount, LUCY_WINDOWS } from '../test/cloudAccount';
import { feelOff } from '../test/feel';
import { setAccountFeatures, setFlags } from '../flags';
import cloudFlags from '../../../src/selecta/flags/cloud.json' with { type: 'json' };
import roomsFlags from '../../../src/selecta/flags/cloud_rooms.json' with { type: 'json' };
import type { Account, BillingStanding } from './api';
import { Billing, CANCEL_TERMS, EVERY_PLAN_DEVICES, EVERY_PLAN_TRANSITIONS, everyPlanIncludes, FIRST_ROOM_FREE, firstRoomFree, PLAN_JOBS, planPaused, PREMIUM_ANCHOR } from './Billing';
import { checkoutProblem } from './checkout';
import { readPriceList, setLivePrices } from './livePrices';
import { PLAN_PRICES, PRICES_INCLUDE_VAT } from './prices';
import { setLandingFlags } from './welcome/landingFlags';
import { CloudError } from './api';

// What the plan cards say (docs/research/worth-paying-for.md section 7): the job each plan does
// (billing.plan_jobs), Premium beside what it takes the place of on a night and a per-day figure
// beside each monthly price (billing.price_anchor), and how cancelling works by Continue
// (billing.cancel_terms). Each is its own flag, and with a flag off its part of the page reads
// exactly as it did before. A paused plan (billing.pause) is at the end.

// Same disk access as importBoundaries.test.ts: the app's tsconfig has no Node types.
const node = (globalThis as unknown as { process: { cwd(): string; getBuiltinModule(id: string): unknown } }).process;
const fs = node.getBuiltinModule('node:fs') as { readFileSync(path: string, encoding: 'utf8'): string };
const repoFile = (path: string) => fs.readFileSync(`${node.cwd()}/../${path}`, 'utf8');

afterEach(() => {
  setFlags(null);
  setAccountFeatures(null);
  setLivePrices(null);
  setLandingFlags(null);
});

const noop = () => {};
const CARD_FLAGS = ['billing.plan_jobs', 'billing.price_anchor', 'billing.cancel_terms'] as const;
const ALL_OFF = Object.fromEntries(CARD_FLAGS.map((id) => [id, false]));
const EM_DASH = String.fromCharCode(0x2014);

type Options = { features?: Record<string, boolean>; local?: boolean; plan?: string; locks?: Record<string, string>; standing?: BillingStanding; rooms?: Account['rooms'] };
function account({ features = {}, local = false, plan = 'free', locks = {}, standing, rooms }: Options = {}): Account {
  // a local-first account keeps no songs in a cloud library
  const base = cloudAccount({ plan, ...(local ? { used: 0 } : {}) });
  return {
    ...base,
    features,
    feature_locks: locks,
    billing: { ...base.billing!, standing: standing ?? null },
    ...(local ? { experience: { local_first: true, hosted: false } } : {}),
    ...(rooms ? { rooms } : {}),
  };
}
const show = (options: Options = {}) => render(<Billing account={account(options)} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
const planCard = (plan: string) => screen.getByRole('radio', { name: new RegExp(`^${plan}`) }).closest('label') as HTMLElement;
const headline = (plan: string) => planCard(plan).querySelector('.cloud-plan-headline')!.textContent;
const axisNames = (plan: string) => [...planCard(plan).querySelectorAll('.cloud-plan-axes li b')].map((name) => name.textContent);
/** The page's markup without the ids React makes up afresh for each render. */
const markup = (html: string) => html.replace(/\b(id|for|name|aria-labelledby|aria-describedby|aria-controls)="[^"]*"/g, '');

describe('plan cards that sell the job (billing.plan_jobs)', () => {
  it('lead with the job each plan does for a local-first account, and keep Lucy to one level line', () => {
    show({ local: true });
    expect(headline('Standard')).toBe('Your own DJ, planning with you');
    expect(headline('Premium')).toBe('Host the night: guests request, you stay in charge');
    for (const plan of ['Standard', 'Premium']) {
      expect(axisNames(plan).filter((name) => name === 'Lucy')).toHaveLength(1);
      // what every plan has is no longer repeated on each card
      expect(axisNames(plan)).not.toContain('Devices');
    }
    expect(axisNames('Standard')).toEqual(['Lucy', 'Discovery']);
    expect(axisNames('Premium')).toEqual(['Rooms', 'Lucy', 'Discovery']);
    expect(planCard('Standard')).toHaveTextContent('Lucy Standard: more of Lucy than Free.');
    expect(planCard('Premium')).toHaveTextContent('Lucy Advanced: the most of Lucy of any plan.');
  });

  it('says once, under the cards, what every plan includes: the transitions, Free too, and devices', () => {
    show({ local: true });
    const shared = screen.getByTestId('every-plan');
    expect(shared).toHaveTextContent('Every plan includes the transitions themselves, on Free too, and signing in on up to 10 devices, playing on one at a time.');
    // one line for both cards, outside them
    expect(shared.closest('label')).toBeNull();
    expect(document.body.textContent!.match(/up to 10 devices/g)).toHaveLength(1);
  });

  it('never names devices to an account that has none, on the shared line or on a card', () => {
    show({ local: true, features: { devices: false } });
    expect(screen.getByTestId('every-plan')).toHaveTextContent(/^Every plan includes the transitions themselves, on Free too\.$/);
    expect(document.body.textContent).not.toMatch(/devices/i);
    expect(everyPlanIncludes({ features: { devices: false } })).toBe(`${EVERY_PLAN_TRANSITIONS}.`);
    expect(everyPlanIncludes({ features: {} })).toBe(`${EVERY_PLAN_TRANSITIONS}, and ${EVERY_PLAN_DEVICES}.`);
  });

  it('the device numbers on the shared line are every plan’s in the catalogue, Free included', () => {
    const plans = repoFile('src/selecta/billing/plans.py');
    const signedIn = [...plans.matchAll(/devices_signed_in=(\d+)/g)].map((found) => found[1]);
    const playing = [...plans.matchAll(/devices_playing=(\d+)/g)].map((found) => found[1]);
    // Free, Standard and Premium each set them once; the v2 plans copy them unchanged
    expect(signedIn).toEqual(['10', '10', '10']);
    expect(playing).toEqual(['1', '1', '1']);
    expect(EVERY_PLAN_DEVICES).toContain('up to 10 devices');
    expect(EVERY_PLAN_DEVICES).toContain('one at a time');
    // and no plan's own flags gate the mixing: only Rooms and Lucy's deep plan are Premium's
    const premiumOnly = plans.slice(plans.indexOf('PREMIUM_ONLY = frozenset('), plans.indexOf('FREE_1 = Plan('));
    expect(premiumOnly).toMatch(/"rooms"/);
    expect(premiumOnly).not.toMatch(/transition|mix|blend/i);
  });

  it('names a job only where the account can see what does it', () => {
    // no Rooms and no teaser: Premium is not sold as hosting; no Lucy: Standard is not sold as planning
    const { unmount } = show({ local: true, features: { rooms: false, lucy: false } });
    expect(headline('Standard')).toBe('Scheduled discovery');
    expect(headline('Premium')).toBe('Bigger discovery');
    expect(document.body.textContent).not.toMatch(/Lucy|Rooms|guests request|planning with you/);
    unmount();
    // Rooms locked to Premium is a teaser, which is exactly what the card sells
    show({ local: true, features: { rooms: false }, locks: { rooms: 'premium' } });
    expect(headline('Premium')).toBe(PLAN_JOBS.premium);
  });

  it('a hosted account reads the job first and its storage after it', () => {
    show();
    expect(headline('Standard')).toBe(PLAN_JOBS.standard);
    expect(headline('Premium')).toBe(PLAN_JOBS.premium);
    expect(planCard('Standard')).toHaveTextContent('50 GB of Cloud storage. More room for your working library.');
    expect(planCard('Premium')).toHaveTextContent('100 GB of Cloud storage. Priority processing and guest request rooms.');
    expect(screen.getByTestId('every-plan')).toBeInTheDocument();
  });

  it('a hosted account without Rooms or Lucy keeps its storage headline', () => {
    show({ features: { rooms: false, lucy: false } });
    expect(headline('Standard')).toBe('50 GB');
    expect(headline('Premium')).toBe('100 GB');
    expect(document.body.textContent).not.toMatch(/guests request|planning with you|request rooms/);
  });

  it('the checkout summary repeats the job of the chosen plan', async () => {
    show({ local: true });
    const summary = () => document.querySelector('.cloud-checkout-summary-plan');
    expect(summary()).toHaveTextContent(`Standard ${PLAN_JOBS.standard}`);
    await userEvent.click(screen.getByRole('radio', { name: /^Premium/ }));
    expect(summary()).toHaveTextContent(`Premium ${PLAN_JOBS.premium}`);
  });

  it('keeps Standard and Monthly chosen to begin with, and never describes Lucy in turns or by model', () => {
    show({ local: true });
    expect(screen.getByRole('radio', { name: /^Standard/ })).toBeChecked();
    expect(screen.getByRole('button', { name: 'Monthly' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Annual' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('region', { name: 'Upgrade your plan' }).textContent).not.toMatch(/turn|token|Sonnet|Opus|Haiku|Claude/i);
  });

  it('off: the cards read as before, with Devices on each and no shared line', () => {
    show({ local: true, features: { 'billing.plan_jobs': false } });
    expect(headline('Standard')).toBe('More from Lucy');
    expect(headline('Premium')).toBe('Rooms and Lucy Advanced');
    expect(axisNames('Standard')).toEqual(['Lucy', 'Discovery', 'Devices']);
    expect(axisNames('Premium')).toEqual(['Rooms', 'Lucy', 'Discovery', 'Devices']);
    expect(planCard('Premium')).toHaveTextContent('Devices Sign in on up to 10 devices and play on one at a time.');
    expect(screen.queryByTestId('every-plan')).toBeNull();
    expect(document.body.textContent).not.toContain('Every plan includes');
    expect(document.body.textContent).not.toMatch(/guests request|planning with you/);
  });

  it('off for a hosted account: the storage headline and its one line, as before', () => {
    show({ features: { 'billing.plan_jobs': false } });
    expect(headline('Standard')).toBe('50 GB');
    expect(planCard('Standard').querySelector('.cloud-plan-headline + p')).toHaveTextContent(/^More room for your working library\.$/);
    expect(planCard('Premium').querySelector('.cloud-plan-headline + p')).toHaveTextContent(/^Priority processing and guest request rooms\.$/);
    expect(document.body.textContent).not.toMatch(/of (Cloud )?storage\./);
  });
});

describe('Premium beside a night, and a per-day figure (billing.price_anchor)', () => {
  it('sets Premium beside what it takes the place of, never beside another app or a made-up old price', () => {
    show({ local: true });
    const anchor = planCard('Premium').querySelector('.cloud-price-anchor');
    expect(anchor).toHaveTextContent(PREMIUM_ANCHOR);
    expect(PREMIUM_ANCHOR).toBe('It takes the place of a hired DJ for the night, a request app and a set planned by hand, for less than a round of drinks a month.');
    expect(planCard('Standard').querySelector('.cloud-price-anchor')).toBeNull();
    const cards = screen.getByRole('region', { name: 'Upgrade your plan' });
    expect(cards.textContent).not.toMatch(/Spotify|Apple|djay|Serato|\bwas £|\bwas \d|normally|usually £|% off|save \d+%/i);
    expect(cards.querySelector('s, del, strike')).toBeNull();
  });

  it('shows a small per-day figure beside each monthly price, worked out from that price', () => {
    feelOff();
    show({ local: true });
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent('£6.99 / month about 23p a day');
    expect(planCard('Premium').querySelector('.cloud-price')).toHaveTextContent('£12.99 / month about 43p a day');
    // beside the price, never instead of it: the monthly figure is still the first and largest thing
    const price = planCard('Standard').querySelector('.cloud-price')!;
    expect(price.firstChild!.textContent).toBe('£6.99');
    expect(price.querySelector('.cloud-price-day')!.tagName).toBe('SMALL');
    // 12 monthly payments over 365 days, to the nearest penny
    expect(Math.round((699 * 12) / 365)).toBe(23);
    expect(Math.round((1299 * 12) / 365)).toBe(43);
  });

  it('drops the per-day figure for the yearly price, where it would not be that price’s', async () => {
    feelOff();
    show({ local: true });
    await userEvent.click(screen.getByRole('button', { name: 'Annual' }));
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent(/^£59 \/ year$/);
    expect(document.body.textContent).not.toMatch(/a day/);
    // the honest yearly comparison is still there
    expect(screen.getByText('£4.92 a month, billed yearly. Save £24.88.')).toBeInTheDocument();
  });

  it('only names a request app where the card sells Rooms', () => {
    const { unmount } = show({ local: true, features: { rooms: false } });
    expect(document.querySelector('.cloud-price-anchor')).toBeNull();
    expect(document.body.textContent).not.toMatch(/request app|hired DJ/);
    unmount();
    show({ features: { rooms: false }, locks: { rooms: 'premium' } });
    expect(planCard('Premium').querySelector('.cloud-price-anchor')).toHaveTextContent(PREMIUM_ANCHOR);
  });

  it('the summary of the chosen plan and the line by Continue keep the plain monthly price', async () => {
    feelOff();
    show({ local: true });
    for (const box of screen.getAllByRole('checkbox')) await userEvent.click(box);
    expect(screen.getByText('Standard, £6.99 / month. Payment is taken by Stripe.')).toBeInTheDocument();
  });

  it('off: no line beside Premium and no per-day figure', () => {
    feelOff();
    show({ local: true, features: { 'billing.price_anchor': false } });
    expect(document.querySelector('.cloud-price-anchor')).toBeNull();
    expect(document.querySelector('.cloud-price-day')).toBeNull();
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent(/^£6\.99 \/ month$/);
    expect(document.body.textContent).not.toMatch(/a day|round of drinks|hired DJ/);
  });
});

describe('how cancelling works, by Continue (billing.cancel_terms)', () => {
  it('says where to cancel, that the plan runs to the end of the paid period, and that nothing is deleted', () => {
    show();
    const line = screen.getByTestId('cancel-terms');
    expect(line).toHaveTextContent('Cancel any time from this page, in the Stripe billing portal. Your plan runs to the end of the period you paid for, then you’re on Free, and nothing in your library is deleted.');
    expect(line).toHaveTextContent(CANCEL_TERMS);
    // by the button it is about: after the row that holds Continue, inside the same card
    const row = screen.getByRole('button', { name: 'Continue with Standard' }).parentElement!;
    expect(row.nextElementSibling).toBe(line);
    // the 14-day right stays where it was, in the consent form above
    expect(within(document.querySelector('fieldset.cloud-legal') as HTMLElement).getByText(/UK law gives you 14 days to cancel/)).toBeInTheDocument();
  });

  it('claims no refund terms and no click count, and never leans on the person to stay', () => {
    expect(CANCEL_TERMS).not.toMatch(/refund|money back|guarantee|two clicks|\d+ clicks|sorry|miss|lose|are you sure/i);
    for (const words of [CANCEL_TERMS, PREMIUM_ANCHOR, EVERY_PLAN_TRANSITIONS, EVERY_PLAN_DEVICES, ...Object.values(PLAN_JOBS)]) {
      expect(words).not.toContain(EM_DASH);
      expect(words).not.toMatch(/not yet|coming soon/i);
    }
  });

  it('says what the portal configuration and the billing chapter say', () => {
    const portal = repoFile('src/selecta/billing/branding.py');
    expect(portal).toContain('"features[subscription_cancel][enabled]": "true"');
    expect(portal).toContain('"features[subscription_cancel][mode]": "at_period_end"');
    const chapter = repoFile('docs/saas/08-billing.md');
    expect(chapter).toContain('| Cancel | Paid features until period end, then Free |');
    expect(chapter.replace(/\s+/g, ' ')).toContain(CANCEL_TERMS.replace('’', "'"));
  });

  it('is not said where there is no portal to cancel in, or nothing to continue to', () => {
    const { unmount } = show({ features: { 'billing.portal': false } });
    expect(screen.queryByTestId('cancel-terms')).toBeNull();
    unmount();
    const closed = account();
    closed.billing = { ...closed.billing!, checkout_available: false };
    render(<Billing account={closed} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.queryByTestId('cancel-terms')).toBeNull();
  });

  it('off: nothing is added by Continue', () => {
    show({ features: { 'billing.cancel_terms': false } });
    expect(screen.queryByTestId('cancel-terms')).toBeNull();
    expect(document.body.textContent).not.toContain('Cancel any time from this page');
    const row = screen.getByRole('button', { name: 'Continue with Standard' }).parentElement!;
    expect(row.nextElementSibling).toBeNull();
  });
});

describe('with all three off, Plan & billing is the page it was', () => {
  const OLD_WORDS = ['More from Lucy', 'Rooms and Lucy Advanced', 'Sign in on up to 10 devices and play on one at a time.'];
  const NEW_WORDS = ['Every plan includes', 'planning with you', 'guests request', 'round of drinks', 'a day', 'Cancel any time from this page'];

  it('for a local-first account', () => {
    feelOff();
    show({ local: true, features: ALL_OFF });
    for (const words of OLD_WORDS) expect(document.body.textContent).toContain(words);
    for (const words of NEW_WORDS) expect(document.body.textContent).not.toContain(words);
    expect(document.querySelectorAll('.cloud-price-day, .cloud-price-anchor, .cloud-plan-shared, .cloud-cancel-terms')).toHaveLength(0);
    // each card is its pick row, its price, its headline and its list, and nothing else
    expect([...planCard('Standard').children].map((child) => child.className)).toEqual(['cloud-plan-pick', 'cloud-price', 'cloud-plan-headline', 'acct-includes cloud-plan-axes']);
  });

  it('for a hosted account', () => {
    feelOff();
    show({ features: ALL_OFF });
    for (const words of NEW_WORDS) expect(document.body.textContent).not.toContain(words);
    expect([...planCard('Premium').children].map((child) => child.tagName)).toEqual(['SPAN', 'P', 'STRONG', 'P']);
    expect(planCard('Premium')).toHaveTextContent(/^PremiumMost room to play£12\.99 \/ month100 GBPriority processing and guest request rooms\.$/);
  });

  it('each flag adds only its own part: turning one on leaves the other two parts as they were', () => {
    feelOff();
    const page = (features: Record<string, boolean>) => {
      const view = show({ local: true, features });
      const html = markup(view.container.innerHTML);
      view.unmount();
      return html;
    };
    const base = page(ALL_OFF);
    const cancel = page({ ...ALL_OFF, 'billing.cancel_terms': true });
    expect(cancel).not.toBe(base);
    expect(cancel.replace(/<p class="cloud-hint cloud-cancel-terms"[^>]*>[^<]*<\/p>/, '')).toBe(base);
    const anchor = page({ ...ALL_OFF, 'billing.price_anchor': true });
    expect(anchor).not.toBe(base);
    expect(anchor.replace(/ <small class="cloud-price-day">[^<]*<\/small>/g, '').replace(/<p class="cloud-price-anchor">[^<]*<\/p>/, '')).toBe(base);
  });
});

describe('the first room is on us, on Premium’s card (rooms.first_free)', () => {
  const FREE_ROOM = { first_free: 'available', plan: 'premium' } as const;
  const line = () => document.querySelector('.cloud-plan-first-room');

  it('says a host’s first room is free on any plan, on the card of the plan Rooms belong to', () => {
    show({ local: true, rooms: FREE_ROOM });
    expect(planCard('Premium').querySelector('.cloud-plan-first-room')).toHaveTextContent(/^Your first room is free on any plan\.$/);
    expect(planCard('Standard').querySelector('.cloud-plan-first-room')).toBeNull();
    expect(FIRST_ROOM_FREE).toBe('Your first room is free on any plan.');
  });

  it('a hosted account reads it too, after what Premium includes', () => {
    show({ rooms: FREE_ROOM });
    expect(planCard('Premium').lastElementChild).toBe(line());
    expect(line()).toHaveTextContent(FIRST_ROOM_FREE);
  });

  it('is only said while the free room is still unopened, so it is true for whoever reads it', () => {
    for (const first_free of ['in_use', 'used', null] as const) {
      const view = show({ local: true, rooms: { first_free, plan: 'premium' } });
      expect(line(), String(first_free)).toBeNull();
      view.unmount();
    }
    // an older server says nothing about a free room, and neither does the card
    show({ local: true });
    expect(line()).toBeNull();
    expect(document.body.textContent).not.toMatch(/first room|free room/i);
  });

  it('off for the account: the card says nothing about a free room, whatever the server sent', () => {
    show({ local: true, rooms: FREE_ROOM, features: { 'rooms.first_free': false } });
    expect(line()).toBeNull();
    expect(document.body.textContent).not.toMatch(/first room|free room/i);
    expect(firstRoomFree({ features: { 'rooms.first_free': false }, rooms: FREE_ROOM })).toBe(false);
    expect(firstRoomFree({ features: {}, rooms: FREE_ROOM })).toBe(true);
  });

  it('is not said on a card that does not sell Rooms to this account', () => {
    show({ local: true, rooms: FREE_ROOM, features: { rooms: false } });
    expect(line()).toBeNull();
  });

  it('the flag sweeps Plan & billing, and its words are in the line', () => {
    const flag = (roomsFlags.flags as unknown as Record<string, { surfaces?: string[]; words?: string[] }>)['rooms.first_free'];
    expect(flag.surfaces).toContain('cloud.billing');
    expect(flag.words!.some((words) => FIRST_ROOM_FREE.includes(words))).toBe(true);
  });
});

describe('the built-in prices on the cards (T-20261124-797a)', () => {
  it('are the prices the Stripe catalogue is created with, so a fallback changed in one place fails here', () => {
    // setup_cloud_catalog.py STRIPE_TEST_CATALOG is what setup_cloud.py creates in Stripe
    const catalogue = repoFile('setup_cloud_catalog.py');
    const block = catalogue.slice(catalogue.indexOf('STRIPE_TEST_CATALOG = {'), catalogue.indexOf('STRIPE_BUSINESS_TEST_CATALOG = {'));
    const pence = (plan: string) => {
      const found = block.slice(block.indexOf(`"${plan}": {`)).match(/"prices": \{"month": (\d+), "year": (\d+)\}/)!;
      return { month: Number(found[1]), year: Number(found[2]) };
    };
    for (const plan of ['standard', 'premium'] as const) {
      expect({ month: PLAN_PRICES[plan].monthPence, year: PLAN_PRICES[plan].yearPence }).toEqual(pence(plan));
    }
    expect(pence('premium')).toEqual({ month: 1299, year: 10900 }); // the owner's decision of 2026-11-26
  });

  it('are printed on the cards from that one place, monthly and yearly', async () => {
    feelOff();
    show({ local: true });
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent(PLAN_PRICES.standard.month);
    expect(planCard('Premium').querySelector('.cloud-price')).toHaveTextContent(PLAN_PRICES.premium.month);
    await userEvent.click(screen.getByRole('button', { name: 'Annual' }));
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent(PLAN_PRICES.standard.year);
    expect(planCard('Premium').querySelector('.cloud-price')).toHaveTextContent(PLAN_PRICES.premium.year);
  });
});

describe('the prices Stripe has now (billing.live_prices)', () => {
  const LIVE = { source: 'stripe', currency: 'gbp', prices_include_vat: true, plans: [{ id: 'free', month: 0, year: 0 }, { id: 'standard', month: 799, year: 6900 }, { id: 'premium', month: 1499, year: 12900 }] };
  const live = (answer: unknown = LIVE) => {
    setLandingFlags({ 'billing.live_prices': true });
    setLivePrices(readPriceList(answer));
  };

  it('are on the cards, in the per-day figure, the yearly comparison and the line beside Continue', async () => {
    feelOff();
    live();
    show({ local: true });
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent('£7.99 / month');
    expect(planCard('Standard').querySelector('.cloud-price-day')).toHaveTextContent('about 26p a day');
    expect(planCard('Premium').querySelector('.cloud-price')).toHaveTextContent('£14.99 / month');
    expect(planCard('Premium').querySelector('.cloud-price-day')).toHaveTextContent('about 49p a day');
    for (const box of screen.getAllByRole('checkbox')) await userEvent.click(box);
    expect(screen.getByText('Standard, £7.99 / month. Payment is taken by Stripe.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Annual' }));
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent('£69 / year');
    // 6900 / 12 is 5.75 a month; twelve months at 7.99 is 95.88, so 26.88 is saved
    expect(planCard('Standard').querySelector('.cloud-price-note')).toHaveTextContent('£5.75 a month, billed yearly. Save £26.88.');
    expect(planCard('Premium').querySelector('.cloud-price-note')).toHaveTextContent('£10.75 a month, billed yearly. Save £50.88.');
    expect(screen.getByText('Standard, £69 / year. Payment is taken by Stripe.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('radio', { name: /^Premium/ }));
    expect(screen.getByText('Premium, £129 / year. Payment is taken by Stripe.')).toBeInTheDocument();
    // no built-in figure is left anywhere on the page
    expect(document.body.textContent).not.toMatch(/6\.99|12\.99|£59|£109|23p|43p/);
  });

  it('say Prices include VAT only when Stripe reports every price as tax inclusive', () => {
    feelOff();
    live();
    const { unmount } = show({ local: true });
    expect(screen.getByTestId('prices-include-vat')).toHaveTextContent(PRICES_INCLUDE_VAT);
    const flag = (cloudFlags.flags as unknown as Record<string, { words: string[]; surfaces: string[]; routes: string[] }>)['billing.live_prices'];
    expect(PRICES_INCLUDE_VAT).toContain(flag.words[0]);
    expect(flag.surfaces).toEqual(['cloud.billing']);
    expect(flag.routes).toEqual(['GET /api/billing/prices']);
    unmount();
    live({ ...LIVE, prices_include_vat: false });
    show({ local: true });
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent('£7.99 / month');
    expect(screen.queryByTestId('prices-include-vat')).toBeNull();
    expect(document.body.textContent).not.toMatch(/VAT/);
  });

  it.each([
    ['the build has the flag off', () => { live(); setLandingFlags({ 'billing.live_prices': false }); }, {}],
    ['the account has the flag off', () => live(), { 'billing.live_prices': false }],
    ['the service has not been heard', () => setLivePrices(readPriceList(LIVE)), {}],
    ['the service is showing its built-in prices', () => live({ ...LIVE, source: 'catalogue' }), {}],
  ])('are the built-in ones, exactly as before, when %s', (_name, arrange, features: Record<string, boolean>) => {
    feelOff();
    const before = markup(show({ local: true }).container.innerHTML);
    document.body.innerHTML = '';
    arrange();
    // the app gives the account's features to the one flag read as soon as the account loads
    if (Object.keys(features).length) setAccountFeatures(features);
    const after = markup(show({ local: true, features }).container.innerHTML);
    expect(after).toBe(before);
    expect(planCard('Standard').querySelector('.cloud-price')).toHaveTextContent(PLAN_PRICES.standard.month);
    expect(screen.queryByTestId('prices-include-vat')).toBeNull();
  });
});

describe('the flags themselves', () => {
  const flags = cloudFlags.flags as unknown as Record<string, { requires?: string[]; words?: string[]; surfaces?: string[]; modes?: string[] }>;

  it('each has its own entry on Plan & billing, needs checkout, and names words only its part shows', () => {
    for (const id of CARD_FLAGS) {
      expect(flags[id], id).toBeTruthy();
      expect(flags[id].surfaces).toEqual(['cloud.billing']);
      expect(flags[id].modes).toEqual(['cloud']);
      expect(flags[id].requires).toContain('billing.checkout');
    }
    // cancelling is in the portal, so the line about it needs the portal as well
    expect(flags['billing.cancel_terms'].requires).toContain('billing.portal');
    // the browser sweep looks for these words with the flag off: each must be what its part says
    expect(`Every plan includes ${everyPlanIncludes({ features: {} })}`).toContain(flags['billing.plan_jobs'].words![0]);
    expect(PREMIUM_ANCHOR).toContain(flags['billing.price_anchor'].words![0]);
    expect(CANCEL_TERMS).toContain(flags['billing.cancel_terms'].words![0]);
  });
});

describe('a paused plan (billing.pause)', () => {
  const AT = Date.UTC(2026, 11, 4, 12) / 1000;
  const paused: BillingStanding = { state: 'paused', plan_label: 'Premium', at: AT, key: 'paused:sub_1:1', can_manage: true };
  const ON = { 'billing.standing': true, 'billing.portal': true, 'billing.pause': true };

  it('says the plan is paused and offers the portal, not another checkout', async () => {
    let opened = 0;
    render(<Billing account={account({ standing: paused, features: ON })} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={() => { opened += 1; }} />);
    expect(screen.getByRole('status')).toHaveTextContent(/^Your Premium plan has been paused since .*2026.* and won’t renew while it is\. You’re on Free until it starts again\. Your music and mixes are still here\./);
    // the plan picker would start a second subscription beside the paused one
    expect(screen.queryByRole('radio')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Continue with/ })).toBeNull();
    expect(screen.queryByText('Before subscribing')).toBeNull();
    expect(screen.queryByText(/Upgrade whenever you like/)).toBeNull();
    // starting it again, or cancelling it, is in the portal
    await userEvent.click(screen.getByRole('button', { name: 'Start it again' }));
    await userEvent.click(screen.getByRole('button', { name: 'Open billing portal' }));
    expect(opened).toBe(2);
    expect(document.querySelector('.acct-plan-name')).toHaveTextContent('Free');
  });

  it('over its storage while paused, it is told what opens uploads again, not to upgrade', () => {
    const over = account({ standing: paused, features: ON });
    const { unmount } = render(<Billing account={over} blocked busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.getByText('Uploads and exports open again as soon as your plan has started again.')).toBeInTheDocument();
    expect(screen.queryByText(/Upgrading lifts the pause/)).toBeNull();
    unmount();
    // with pausing off the page says what it always said to a Free account over its storage
    render(<Billing account={account({ standing: paused, features: { ...ON, 'billing.pause': false } })} blocked busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.getByText('Upgrading lifts the pause on uploads and exports as soon as your new plan is confirmed.')).toBeInTheDocument();
    expect(screen.queryByText(/has started again/)).toBeNull();
  });

  it('holds nothing hostage and leans on nobody', () => {
    render(<Billing account={account({ standing: paused, features: ON })} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.getByRole('status').textContent).not.toMatch(/lose|miss out|sorry to see|are you sure|deleted unless/i);
    expect(screen.getByRole('button', { name: 'Dismiss' })).toBeInTheDocument();
  });

  it('off: a paused plan is said nowhere and the page is the Free page it was', () => {
    const off = { ...ON, 'billing.pause': false };
    const { container, unmount } = render(<Billing account={account({ standing: paused, features: off })} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(document.body.textContent).not.toMatch(/paused|until it starts again/);
    expect(screen.getAllByRole('radio')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Open billing portal' })).toBeNull();
    const withPause = markup(container.innerHTML);
    unmount();
    const plain = render(<Billing account={account({ features: off })} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(markup(plain.container.innerHTML)).toBe(withPause);
  });

  it('reads the pause only from the server’s word and the flag', () => {
    expect(planPaused(account({ standing: paused, features: ON }))).toBe(true);
    expect(planPaused(account({ standing: paused, features: { ...ON, 'billing.pause': false } }))).toBe(false);
    expect(planPaused(account({ standing: { ...paused, state: 'cancelling' }, features: ON }))).toBe(false);
    expect(planPaused(account({ features: ON }))).toBe(false);
  });

  it('a checkout the server refuses for a paused plan is said in plain words', () => {
    const said = checkoutProblem(new CloudError('subscription paused', 409, 'subscription_paused'));
    expect(said).toBe('Your plan is paused. Start it again from the billing portal. Nothing was charged.');
    expect(said).not.toMatch(/subscription_paused/);
  });

  it('the flag needs the portal and the billing notices, and its words are the notice’s own', () => {
    const flag = (cloudFlags.flags as unknown as Record<string, { requires?: string[]; words?: string[] }>)['billing.pause'];
    expect(flag.requires).toEqual(['billing.portal', 'billing.standing']);
    expect('You’re on Free until it starts again.').toContain(flag.words![0]);
  });

  it('Lucy’s level line on the plan a paused account is on stays a level line', () => {
    const local = { ...account({ standing: paused, features: ON, local: true }), usage: cloudAccount({ lucyWindows: LUCY_WINDOWS }).usage };
    render(<Billing account={local} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.getByRole('region', { name: 'Your plan' }).textContent).not.toMatch(/turn|token|Sonnet|Opus|Haiku|Claude/i);
  });
});
