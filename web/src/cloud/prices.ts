// The SelectaDJ plan prices, kept in one place so the landing page and the plan cards always say
// the same thing. These are the built-in prices: what is drawn at once, and what stays when the
// live ones cannot be read. With `billing.live_prices` on, livePrices.ts asks the service for the
// prices Stripe has now (the ones Checkout charges) and both pages swap to them if they differ.
// Amounts are in pence and match the Stripe catalogue that setup_cloud_catalog.py creates
// (STRIPE_TEST_CATALOG: Standard 699 and 5900, Premium 1299 and 10900, in GBP).
// prices.test.ts reads that file and fails if the two ever drift apart.

export type PlanId = 'free' | 'standard' | 'premium';
export type PaidPlanId = Exclude<PlanId, 'free'>;

export type PlanPrice = {
  id: PlanId;
  name: string;
  /** Pence charged each month; 0 for Free. */
  monthPence: number;
  /** Pence charged each year on the yearly price; 0 for Free. */
  yearPence: number;
  /** The monthly price as the plan cards print it: "£6.99 / month". */
  month: string;
  /** The yearly price as the plan cards print it: "£59 / year". */
  year: string;
};

/** Pence as money: 699 is "£6.99", 5900 is "£59", 23 is "23p" and 0 is "£0". */
export function formatPence(pence: number): string {
  const whole = Math.round(pence);
  if (whole > 0 && whole < 100) return `${whole}p`;
  const pounds = whole / 100;
  return Number.isInteger(pounds) ? `£${pounds}` : `£${pounds.toFixed(2)}`;
}

function plan(id: PlanId, name: string, monthPence: number, yearPence: number): PlanPrice {
  return {
    id,
    name,
    monthPence,
    yearPence,
    month: `${formatPence(monthPence)} / month`,
    year: `${formatPence(yearPence)} / year`,
  };
}

export type PlanPrices = Readonly<Record<PlanId, PlanPrice>>;

export const PLAN_PRICES: PlanPrices = {
  free: plan('free', 'Free', 0, 0),
  standard: plan('standard', 'Standard', 699, 5900),
  premium: plan('premium', 'Premium', 1299, 10900),
};

/** The price list with other amounts for the paid plans, printed the same way. Free stays free,
 * and the names stay the built-in ones (of `names`, v2's unless another list is given). */
export function planPrices(pence: Readonly<Record<PaidPlanId, { month: number; year: number }>>, names: PlanPrices = PLAN_PRICES): PlanPrices {
  return {
    free: names.free,
    standard: plan('standard', names.standard.name, pence.standard.month, pence.standard.year),
    premium: plan('premium', names.premium.name, pence.premium.month, pence.premium.year),
  };
}

/** Said under the prices only when Stripe reports every price as tax inclusive (livePrices.ts). */
export const PRICES_INCLUDE_VAT = 'Prices include VAT.';

/** The plans in the order they are shown: cheapest first. */
export const PLAN_ORDER: readonly PlanId[] = ['free', 'standard', 'premium'];

/** What the monthly price comes to per day, averaged over a year (12 months over 365 days), in
 * whole pence: Standard is 23 and Premium 43. 0 for Free. */
export function perDayPence(price: PlanPrice): number {
  return Math.round((price.monthPence * 12) / 365);
}

/** The per-day figure in words ("about 23p a day"), always shown beside the monthly price and
 * never instead of it; null for Free, which costs nothing. */
export function perDayWords(price: PlanPrice): string | null {
  const pence = perDayPence(price);
  return pence > 0 ? `about ${formatPence(pence)} a day` : null;
}

// Plan catalogue v3 (flag `billing.plans_v3`, src/selecta/billing/plans.py): Plus and Pro. The
// ids stay standard and premium, as the server's do. The amounts match CATALOGUE_V3 in
// src/selecta/billing/live_prices.py; prices.test.ts holds the two together.
export const PLAN_PRICES_V3: PlanPrices = {
  free: plan('free', 'Free', 0, 0),
  standard: plan('standard', 'Plus', 799, 6900),
  premium: plan('premium', 'Pro', 1499, 12900),
};

/** The built-in prices of a catalogue version: v3's from 3 on, else the ones above. */
export function builtInPrices(version: number): PlanPrices {
  return version >= 3 ? PLAN_PRICES_V3 : PLAN_PRICES;
}

/** What paying yearly saves against twelve monthly payments, in pence, worked out from the two
 * real prices (never a made-up "was" price); 0 when it saves nothing. */
export function yearlySavingPence(monthPence: number, yearPence: number): number {
  return Math.max(0, monthPence * 12 - yearPence);
}

/** Cloud storage add-ons (flag `billing.storage_addons`, src/selecta/billing/offers.py): shown
 * only to accounts with the hosted grant. The amounts match STORAGE_ADDONS there. */
export type StorageAddonId = 'storage_100' | 'storage_250' | 'storage_500';
export type StorageAddon = { id: StorageAddonId; label: string; monthPence: number; yearPence: number };
export const STORAGE_ADDONS: readonly StorageAddon[] = [
  { id: 'storage_100', label: '100 GB', monthPence: 499, yearPence: 4900 },
  { id: 'storage_250', label: '250 GB', monthPence: 999, yearPence: 9900 },
  { id: 'storage_500', label: '500 GB', monthPence: 1799, yearPence: 17900 },
];
/** The trial locker every v3 plan has for an account with the hosted grant. */
export const TRIAL_LOCKER = { gb: 5, exports: 3 } as const;

/** The Party Night Pass (flag `billing.party_pass`): one Pro room within 24 hours, on Free or Plus. */
export const PARTY_PASS = { pence: 499, hours: 24, guests: 100, roomHours: 12 } as const;

/** Lucy's extra usage packs as Plan and billing names them (flag `billing.lucy_packs`); what is on
 * sale comes from the server's pack catalogue, and these name its price. */
export const LUCY_PACK_OFFERS = [
  { id: 'boost', label: 'Boost', pence: 399 },
  { id: 'marathon', label: 'Marathon', pence: 999 },
] as const;
