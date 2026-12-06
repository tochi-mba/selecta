import { useEffect, useSyncExternalStore } from 'react';
import { apiOrigin } from './api';
import { builtInPrices, LUCY_PACK_OFFERS, PARTY_PASS, PLAN_PRICES, PLAN_PRICES_V3, planPrices, STORAGE_ADDONS, type PaidPlanId, type PlanPrices, type StorageAddon } from './prices';
import { useLandingFlags } from './welcome/landingFlags';

/** The plan prices Stripe has now, for the landing page strip and the plan cards
 * (flag `billing.live_prices`, src/selecta/billing/live_prices.py).
 *
 * Checkout charges the price in Stripe, so that is the price both pages should show. The rules:
 * - The built-in prices (prices.ts) are drawn at once. Nothing waits on the request.
 * - The service is asked once per page load, and only once it has said the flag is on
 *   (welcome/landingFlags.ts hears it on `GET /api/status`, and an account's own features can
 *   switch it off). Off, nothing is asked and the built-in prices stay, exactly as before.
 * - The page swaps only when the live answer differs from what is drawn, so an unchanged price
 *   never causes a second paint.
 * - Anything else (the service says `catalogue`, cannot be reached, or sends something that is
 *   not a whole price list in pounds) keeps the built-in prices and says nothing about VAT.
 * - "Prices include VAT" is said only when the service says so, which it does only when Stripe
 *   reports every price as tax inclusive.
 * The request carries no sign-in: the route is open to everyone and holds no account data. */
export type PriceList = {
  prices: PlanPrices;
  /** True only when Stripe reports every price as tax inclusive. */
  includeVat: boolean;
  source: 'catalogue' | 'stripe';
  /** The plan catalogue the amounts belong to (`billing.plans_v3`); left out, v2. */
  version?: number;
  /** The add-on, pass and pack amounts Stripe has (`storage_100.month`, `party_pass`,
   * `pack.boost`), only those the service read; the rest keep their built-in amount. */
  extras?: Readonly<Record<string, number>>;
};

/** Every extra's built-in amount in pence, by the key the service uses. */
export const EXTRAS_BUILT_IN: Readonly<Record<string, number>> = Object.fromEntries([
  ...STORAGE_ADDONS.flatMap((addon) => [[`${addon.id}.month`, addon.monthPence], [`${addon.id}.year`, addon.yearPence]]),
  ['party_pass', PARTY_PASS.pence],
  ...LUCY_PACK_OFFERS.map((pack) => [`pack.${pack.id}`, pack.pence]),
]);

/** What an extra costs: Stripe's amount when the service read it, else the built-in one. */
export function extraPence(list: PriceList, key: string): number {
  return list.extras?.[key] ?? EXTRAS_BUILT_IN[key];
}

/** The storage add-ons at the amounts to show. */
export function addonsAt(list: PriceList): StorageAddon[] {
  return STORAGE_ADDONS.map((addon) => ({ ...addon, monthPence: extraPence(list, `${addon.id}.month`), yearPence: extraPence(list, `${addon.id}.year`) }));
}

export const BUILT_IN_PRICES: PriceList = { prices: PLAN_PRICES, includeVat: false, source: 'catalogue' };
export const BUILT_IN_PRICES_V3: PriceList = { prices: PLAN_PRICES_V3, includeVat: false, source: 'catalogue', version: 3 };

/** The built-in list of a catalogue version. */
export function builtInList(version: number): PriceList {
  return version >= 3 ? BUILT_IN_PRICES_V3 : BUILT_IN_PRICES;
}

/** How long the request may take before the built-in prices are kept. */
export const PRICES_WAIT_MS = 4000;

let shown: PriceList = BUILT_IN_PRICES;
let asking: Promise<void> | null = null;
const listeners = new Set<() => void>();

function show(next: PriceList) {
  if (next === shown) return;
  shown = next;
  for (const listener of listeners) listener();
}

const PAID: readonly PaidPlanId[] = ['standard', 'premium'];
const wholePence = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value > 0;

/** The service's answer as a price list, or null when it is not one to show: only an answer read
 * from Stripe, in pounds, with a whole monthly and yearly amount for both paid plans. An answer
 * that matches what is built in, with no VAT claim, is the built-in list itself. */
export function readPriceList(said: unknown): PriceList | null {
  if (!said || typeof said !== 'object') return null;
  const answer = said as { source?: unknown; currency?: unknown; prices_include_vat?: unknown; plans?: unknown; catalogue_version?: unknown };
  if (answer.source !== 'stripe' || answer.currency !== 'gbp' || !Array.isArray(answer.plans)) return null;
  // the server says which catalogue its amounts are (v3 once `billing.plans_v3` is on)
  const version = answer.catalogue_version === 3 ? 3 : 2;
  const base = builtInPrices(version);
  const pence = {} as Record<PaidPlanId, { month: number; year: number }>;
  for (const id of PAID) {
    const found = (answer.plans as { id?: unknown; month?: unknown; year?: unknown }[]).find((plan) => plan && plan.id === id);
    if (!found || !wholePence(found.month) || !wholePence(found.year)) return null;
    pence[id] = { month: found.month, year: found.year };
  }
  const includeVat = answer.prices_include_vat === true;
  // only known extras with a whole amount that differs from the built-in one are kept
  const told = (said as { extras?: unknown }).extras;
  const extras = Object.fromEntries(Object.entries(told && typeof told === 'object' ? told as Record<string, unknown> : {})
    .filter(([key, value]) => key in EXTRAS_BUILT_IN && wholePence(value) && value !== EXTRAS_BUILT_IN[key])) as Record<string, number>;
  const moved = Object.keys(extras).length > 0;
  const same = PAID.every((id) => pence[id].month === base[id].monthPence && pence[id].year === base[id].yearPence);
  if (same && !includeVat && !moved) return builtInList(version);
  const list: PriceList = { prices: same ? base : planPrices(pence, base), includeVat, source: 'stripe', ...(moved ? { extras } : {}) };
  return version === 3 ? { ...list, version } : list;
}

/** Ask the service once per page load. Never rejects: no answer keeps the built-in prices. */
export function askLivePrices(get: typeof fetch | undefined = typeof fetch === 'undefined' ? undefined : fetch): Promise<void> {
  if (asking) return asking;
  if (!get) return Promise.resolve();
  const stop = typeof AbortController === 'undefined' ? null : new AbortController();
  const limit = setTimeout(() => stop?.abort(), PRICES_WAIT_MS);
  asking = Promise.resolve()
    .then(() => get(`${apiOrigin}/api/billing/prices`, { signal: stop?.signal }))
    .then(async (response) => (response.ok ? await response.json() as unknown : null))
    .catch(() => null) // no answer: the prices built in stay shown
    .then((said) => {
      clearTimeout(limit);
      const list = readPriceList(said);
      if (list) show(list);
    });
  return asking;
}

/** Set (or with null, forget) the live prices without asking the service: for tests and harnesses. */
export function setLivePrices(list: PriceList | null) {
  asking = list ? Promise.resolve() : null;
  show(list ?? BUILT_IN_PRICES);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

const snapshot = () => shown;

/** The prices to draw: the built-in ones at once, the live ones once heard and only while
 * `billing.live_prices` is on. Asks the service on first use with the flag on. `version` is the
 * catalogue the page shows (3 with `billing.plans_v3` on); live amounts of another catalogue are
 * never drawn under its names. */
export function usePriceList(version = 2): PriceList {
  const on = useLandingFlags()('billing.live_prices');
  const live = useSyncExternalStore(subscribe, snapshot, snapshot);
  useEffect(() => { if (on) void askLivePrices(); }, [on]);
  if (!on) return builtInList(version);
  return (live.version ?? 2) === (version >= 3 ? 3 : 2) ? live : builtInList(version);
}
