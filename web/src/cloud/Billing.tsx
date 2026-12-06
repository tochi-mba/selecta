import { CSSProperties, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { accountFlagOn, FlagId } from '../flags';
import { Account, bytes, holdsHostedStorage, lockedTo, planName } from './api';
import { Badge, Notice, SettingsCard } from './AccountLayout';
import { checkoutAvailable, CheckoutPhase, Consent, consentComplete, NO_CONSENT, UPGRADES_NOT_OPEN } from './checkout';
import { hasMeters, Meters } from './Meters';
import { useNeedsConnection } from './connection';
import { Icon } from '../ui/Icon';
import { countOf } from '../ui/format';
import { BillingStandingNotice, PAUSE_FLAG } from './BillingStanding';
import { ICON_SLOTS, ICON_STROKES } from '../ui/Icon';
import { feelOn, onFeelChange } from '../feel/root';
import { INDICATOR_CLASS, useSlidingIndicator } from '../feel/indicator';
import { NumberRoll } from '../feel/numberRoll';
import { Moment } from '../feel/moment';
import { usePriceList } from './livePrices';
import { builtInPrices, perDayWords, PRICES_INCLUDE_VAT, type PlanPrices } from './prices';
import { ConsentForm } from './BillingConsent';
import { BillingOffers } from './BillingOffers';
import { PurchaseCelebration, useReceipt } from './PurchaseCelebration';
import { listedOn, sellsV3, V3_JOBS, V3_PLANS, V3_STORAGE, V3_STORAGE_ABOUT, type PlanCopy } from './billingPlans';

export { ConsentForm };

// Plan & billing (docs/saas/11-ui-ux.md §11.1): the current plan, the usage meters, and the way
// to change plan, each in its own titled card. A free account picks a plan, ticks the three UK
// consents and continues to Checkout with one button; a paid one upgrades, downgrades or cancels
// in the Stripe portal, where proration and period-end downgrades are handled.

type Interval = 'month' | 'year';
type Paid = 'standard' | 'premium';
/** What the plan picker starts on: the cheaper plan, billed monthly. */
export const DEFAULT_PLAN: Paid = 'standard';
export const DEFAULT_INTERVAL: Interval = 'month';

// The prices come from the one list the landing page reads too (usePriceList: the built-in
// prices.ts at once, Stripe's own when `billing.live_prices` is on and they differ), so the plan
// cards, the checkout summary, the line beside Continue, the yearly comparison and the per-day
// figure can never disagree with each other or with the landing page (T-20261124-797a).
type PlanCard = { id: Paid; name: string; storage: string; month: string; year: string; about: string; featured?: boolean };
function planCards(prices: PlanPrices, v3 = false): PlanCard[] {
  if (v3) {
    // v3 (billing.plans_v3): no bundled storage, only the trial locker; more is an add-on
    return [
      { id: 'standard', name: prices.standard.name, storage: V3_STORAGE, month: prices.standard.month, year: prices.standard.year, about: `Two Hangout Rooms a month. ${V3_STORAGE_ABOUT}` },
      { id: 'premium', name: prices.premium.name, storage: V3_STORAGE, month: prices.premium.month, year: prices.premium.year, about: `Party Rooms with no monthly limit. ${V3_STORAGE_ABOUT}`, featured: true },
    ];
  }
  return [
    { id: 'standard', name: prices.standard.name, storage: '50 GB', month: prices.standard.month, year: prices.standard.year, about: 'More room for your working library.' },
    { id: 'premium', name: prices.premium.name, storage: '100 GB', month: prices.premium.month, year: prices.premium.year, about: 'Priority processing and guest request rooms.', featured: true },
  ];
}

/** The job each paid plan does, as its card's headline (T-20261126-2e99, flag `billing.plan_jobs`):
 * people buy what fits a job, not a list of allowances (docs/research/worth-paying-for.md §3). The
 * host stays in charge because a room's requests wait for the host to approve or pass on them. */
export const PLAN_JOBS: Record<Paid, string> = {
  standard: 'Your own DJ, planning with you',
  premium: 'Host the night: guests request, you stay in charge',
};

/** What every plan has, Free included, said once under the cards instead of on each of them
 * (flag `billing.plan_jobs`). Transitions are gated by no plan (billing/plans.py lists only Rooms
 * and Lucy's deep plan as Premium's own), and the device numbers are every plan's there; a test
 * reads that file, so a plan that changes them fails here. Devices are only named where the
 * account has them. */
export const EVERY_PLAN_TRANSITIONS = 'the transitions themselves, on Free too';
export const EVERY_PLAN_DEVICES = 'signing in on up to 10 devices, playing on one at a time';
export function everyPlanIncludes(account: Pick<Account, 'features'>): string {
  return accountFlagOn('devices', account.features) ? `${EVERY_PLAN_TRANSITIONS}, and ${EVERY_PLAN_DEVICES}.` : `${EVERY_PLAN_TRANSITIONS}.`;
}

/** Premium against the party budget, never against other apps and never against a made-up "was"
 * price (T-20261126-e3bb, owner 2026-11-26: Premium stays at £12.99; flag `billing.price_anchor`).
 * It names what the plan stands in for on a night, and one everyday cost beside the monthly price.
 * Shown only where the card sells Rooms, since a request app is one of the things it replaces. */
export const PREMIUM_ANCHOR = 'It takes the place of a hired DJ for the night, a request app and a set planned by hand, for less than a round of drinks a month.';

/** How cancelling works, by Continue (T-20261126-6a1b, flag `billing.cancel_terms`), exactly as
 * the code has it: cancelling is in the Stripe portal this page opens (billing/branding.py sets it
 * to cancel at the period end), the plan is kept until then and Free follows (stripe_sync.py,
 * docs/saas/08-billing.md §8.3), and going to Free deletes nothing. The 14-day right is said in
 * the consent form above. No refund terms are given: none exist until the refund policy is
 * published (T-20261124-c389), and this line is not part of the versioned consent wording. */
export const CANCEL_TERMS = 'Cancel any time from this page, in the Stripe billing portal. Your plan runs to the end of the period you paid for, then you’re on Free, and nothing in your library is deleted.';

/** The first room is on us (flag `rooms.first_free`, the Rooms work's; owner 2026-11-26): said on
 * Premium's card, the plan Rooms belong to, so a host can try one before paying. Only while this
 * account's free room is still unopened (the server says where it stands), so the line is true
 * for whoever reads it, and only where the flag is on for the account. */
export const FIRST_ROOM_FREE = 'Your first room is free on any plan.';
export function firstRoomFree(account: Pick<Account, 'features' | 'rooms'>): boolean {
  return accountFlagOn('rooms.first_free', account.features) && account.rooms?.first_free === 'available';
}

/** What each paid plan sells to a local-first account (ADR-0464, plan catalogue v2): Rooms, Lucy,
 * devices and discovery. Storage is not a plan line for these accounts, because their music stays
 * on their own devices; prices are the same as the hosted cards. `flag` hides an axis whose
 * feature is off for this account, and Rooms shows only where it is on or a plan-locked teaser. */
type Axis = { name: string; words: string; flag?: FlagId };
/* Each line is drawn as its bold name then its words, so the words never start with the name
   again: "Lucy" then "Standard: ...", which reads "Lucy Standard: ..." once. */
const LOCAL_FIRST_AXES: Record<Paid, { headline: string; eyebrow: string; axes: Axis[] }> = {
  standard: {
    headline: 'More from Lucy',
    eyebrow: 'For everyday mixing',
    axes: [
      { name: 'Lucy', words: 'Standard: more of Lucy than Free.', flag: 'lucy' },
      { name: 'Discovery', words: 'Scheduled discovery sweeps for new links between your songs.' },
      { name: 'Devices', words: 'Sign in on up to 10 devices and play on one at a time.', flag: 'devices' },
    ],
  },
  premium: {
    headline: 'Rooms and Lucy Advanced',
    eyebrow: 'For hosting',
    axes: [
      { name: 'Rooms', words: 'Open a room for up to 100 guests, for up to 12 hours, with song requests.', flag: 'rooms' },
      { name: 'Lucy', words: 'Advanced: the most of Lucy of any plan.', flag: 'lucy' },
      { name: 'Discovery', words: 'Larger scheduled discovery sweeps.' },
      { name: 'Devices', words: 'Sign in on up to 10 devices and play on one at a time.', flag: 'devices' },
    ],
  },
};

/** Lucy on each plan in level words only (ADR-0484 rule 4, ADR-0483 rule 9): no counts and no
 * names of what answers. Used once the server sends the usage read model, which is when the
 * session and week are known; until then the cards use the plainer level words above, which say
 * no period at all, so they stay true whichever allowance the account is on. Lucy is never sold
 * in turns or by model name. Each is drawn after the bold "Lucy", as the axes are. */
export const LUCY_LEVEL_WORDS: Record<'free' | Paid, string> = {
  free: 'Basic: a small share of Lucy each week. Once a session’s share is used, a simpler built-in planner answers until the session ends.',
  standard: 'Standard: more of Lucy each week than Free, with a lighter Lucy for the rest of a session once its share is used.',
  premium: 'Advanced: the most of Lucy each week, with a lighter Lucy for the rest of a session once its share is used.',
};

/** The words a plan card uses for this account: v3's Plus and Pro, else v2's (billingPlans.ts). */
function copyFor(plan: Paid, account: Account): PlanCopy {
  return sellsV3(account) ? V3_PLANS[plan] : LOCAL_FIRST_AXES[plan];
}

/** Whether the server sent the usage read model, so the cards describe Lucy by level. */
const lucyByLevel = (account: Account) => Boolean(account.usage?.lucy_windows);

/** Whether this account's Cloud experience is local-first only, so storage is no part of its plan.
 * One that keeps songs in its cloud library is not, uploads on or not: switched to On this device
 * with songs still uploaded, its cards still say Cloud storage, as the meter beside them shows it
 * in use (T-20261129-5d34). */
export function sellsLocalFirst(account: Account) {
  return account.experience?.local_first === true && !holdsHostedStorage(account);
}

/** Whether this account can see Rooms on a plan card: on for it, or a plan-locked teaser. */
function roomsShown(account: Account) {
  return accountFlagOn('rooms', account.features) || Boolean(lockedTo(account, 'rooms'));
}

function axisShown(axis: Axis, account: Account) {
  if (!axis.flag) return true;
  if (axis.flag === 'rooms') return roomsShown(account);
  return accountFlagOn(axis.flag, account.features);
}

/** `shared`: leave out the lines every plan has, because the upgrade card says them once under
 * the cards (flag `billing.plan_jobs`). The plan this account is on still lists all of its own. */
function shownAxes(plan: Paid, account: Account, shared = false) {
  const axes = copyFor(plan, account).axes.filter((axis) => axisShown(axis, account) && !(shared && axis.name === 'Devices'));
  return lucyByLevel(account) ? axes.map((axis) => (axis.name === 'Lucy' ? { ...axis, words: LUCY_LEVEL_WORDS[plan] } : axis)) : axes;
}

/** Whether this account's plan is paused (billing/standing.py says so) and pausing is on for it. */
export function planPaused(account: Pick<Account, 'billing' | 'features'>): boolean {
  return account.billing?.standing?.state === 'paused' && accountFlagOn(PAUSE_FLAG, account.features);
}

/** Whether the feel's motion is on, read live so turning it off mid-page puts the plain marks back. */
function useFeelMotion() {
  return useSyncExternalStore(onFeelChange, () => feelOn('motion'), () => false);
}

/** The check mark drawn as a stroke that draws itself (.feel-tick), the same size and weight as the
 * Icon it stands in for. Only used while the feel's motion is on, so with it off the page keeps the
 * plain Icon exactly as before. */
function DrawnCheck() {
  const box = ICON_SLOTS.compact;
  return (
    <svg className="ui-icon" data-icon="check" data-size="compact" viewBox="0 0 24 24" width={box} height={box} fill="none" stroke="currentColor" strokeWidth={ICON_STROKES.compact} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path className="feel-tick" pathLength={1} d="m5 12 4 4L19 6" />
    </svg>
  );
}

function AxisList({ axes, cols, draw }: { axes: Axis[]; cols?: boolean; draw?: boolean }) {
  const moving = useFeelMotion();
  // On the current plan the lines arrive one after another and their ticks draw, so what the plan
  // includes reads as a list being checked off; elsewhere the list is as it always was.
  const drawn = draw && moving;
  return (
    <ul className="acct-includes cloud-plan-axes" data-cols={cols && axes.length > 1 ? '2' : undefined} data-stagger={drawn || undefined}>
      {axes.map((axis, index) => (
        <li key={axis.name} style={drawn ? ({ '--i': index } as CSSProperties) : undefined}>
          {drawn ? <DrawnCheck /> : <Icon name="check" size="compact" />}<span><b>{axis.name}</b> {axis.words}</span>
        </li>
      ))}
    </ul>
  );
}

/** A local-first plan's one-line headline, naming only what this account can see. With `jobs`
 * (flag `billing.plan_jobs`) it is the job the plan does, where this account can see what does it:
 * Lucy for Standard's planning, Rooms for Premium's hosting. */
function localHeadline(plan: Paid, account: Account, jobs = false) {
  const sells = copyFor(plan, account);
  const axes = shownAxes(plan, account);
  const rooms = axes.some((axis) => axis.name === 'Rooms');
  const lucy = axes.some((axis) => axis.name === 'Lucy');
  if (sellsV3(account)) {
    if (jobs && (rooms || lucy)) return V3_JOBS[plan];
    return rooms || lucy ? sells.headline : plan === 'premium' ? 'Bigger discovery' : 'Scheduled discovery';
  }
  if (jobs) {
    return plan === 'premium'
      ? (rooms ? PLAN_JOBS.premium : lucy ? 'Lucy Advanced' : 'Bigger discovery')
      : (lucy ? PLAN_JOBS.standard : 'Scheduled discovery');
  }
  return plan === 'premium'
    ? (rooms && lucy ? sells.headline : rooms ? 'Rooms' : lucy ? 'Lucy Advanced' : 'Bigger discovery')
    : (lucy ? sells.headline : 'Scheduled discovery');
}

/** A hosted plan's job (flag `billing.plan_jobs`), or null where this account cannot see what
 * does it, and the card keeps its storage headline as before. */
function hostedJob(plan: Paid, account: Account): string | null {
  if (sellsV3(account)) return roomsShown(account) || accountFlagOn('lucy', account.features) ? V3_JOBS[plan] : null;
  if (plan === 'premium') return roomsShown(account) ? PLAN_JOBS.premium : null;
  return accountFlagOn('lucy', account.features) ? PLAN_JOBS.standard : null;
}

/** The headline the checkout summary repeats for the chosen plan. */
function planHeadline(plan: PlanCard, account: Account, local: boolean, jobs: boolean) {
  if (local) return localHeadline(plan.id, account, jobs);
  return (jobs && hostedJob(plan.id, account)) || plan.storage;
}

/** Whether a card sells Rooms to this account, so the party-budget line can name a request app. */
function sellsRooms(plan: Paid, account: Account, local: boolean) {
  if (plan !== 'premium') return false;
  return local ? shownAxes(plan, account).some((axis) => axis.name === 'Rooms') : roomsShown(account);
}

function LocalFirstPlan({ plan, account, jobs }: { plan: Paid; account: Account; jobs: boolean }) {
  return (
    <>
      <strong className="cloud-plan-headline">{localHeadline(plan, account, jobs)}</strong>
      <AxisList axes={shownAxes(plan, account, jobs)} />
    </>
  );
}

function HostedPlan({ plan, account, jobs }: { plan: PlanCard; account: Account; jobs: boolean }) {
  const job = jobs ? hostedJob(plan.id, account) : null;
  return job
    ? <><strong className="cloud-plan-headline">{job}</strong><p>{`${plan.storage} of Cloud storage. ${aboutPlan(plan, account)}`}</p></>
    : <><strong className="cloud-plan-headline">{plan.storage}</strong><p>{aboutPlan(plan, account)}</p></>;
}

/** What a plan card says it includes, without naming a feature that's switched off for this
 * account (a plan-locked teaser still names it: that's what the plan unlocks). */
function aboutPlan(plan: PlanCard, account: Account) {
  const rooms = accountFlagOn('rooms', account.features) || Boolean(lockedTo(account, 'rooms'));
  return plan.id === 'premium' && !rooms ? 'Priority processing.' : plan.about;
}

/** What the plan this account is on includes, in plain words. Only things the account can
 * actually see: storage for an account that holds any, Lucy where Lucy is on. */
function currentIncludes(account: Account, local: boolean): Axis[] {
  const plan = account.entitlement.plan;
  if (local && (plan === 'standard' || plan === 'premium')) return shownAxes(plan, account);
  const lines: Axis[] = [];
  if (holdsHostedStorage(account)) lines.push({ name: 'Cloud storage', words: `${bytes(account.usage?.storage.limit_bytes ?? account.entitlement.storage_limit_bytes)} for the songs you upload.` });
  const level = lucyByLevel(account) ? (LUCY_LEVEL_WORDS as Record<string, string | undefined>)[plan] : undefined;
  if (account.lucy && accountFlagOn('lucy', account.features)) lines.push({ name: 'Lucy', words: level ?? `${account.lucy.tier.replace(/^Lucy\s+/, '')}.` });
  // what the plan adds in words, which is the same whatever its price is today
  const sold = planCards(builtInPrices(sellsV3(account) ? 3 : 2), sellsV3(account)).find((item) => item.id === plan);
  if (sold && !local) lines.push({ name: 'Extras', words: aboutPlan(sold, account) });
  return lines;
}

/** Whether the library is past the plan's soft cap, a sanity bound (never a refusal). */
export function overSoftCap(account: Account): boolean {
  const library = account.usage?.library;
  return !!library && library.soft_cap > 0 && library.songs > library.soft_cap;
}

/** A price as its figure and its period ("£6.99" and "/ month"), so the figure can be read at a
 * glance. `day` is a small per-day figure drawn beside the period, never instead of the price
 * (flag `billing.price_anchor`). */
function Price({ words, day }: { words: string; day?: string | null }) {
  const [figure, period] = words.split(' / ');
  // the figure rolls to the new price when Monthly and Annual are swapped; it is the same words
  const amount = amountOf(figure);
  return <p className="cloud-price">{amount ? <NumberRoll value={amount.amount} format={() => figure} /> : figure}{period && <small> / {period}</small>}{day && <>{' '}<small className="cloud-price-day">{day}</small></>}</p>;
}

/** The amount in a price ("£59 / year" is 59) with what is written before it ("£"), or null. */
function amountOf(words: string): { before: string; amount: number } | null {
  const found = words.match(/^([^\d]*)(\d+(?:\.\d+)?)/);
  if (!found) return null;
  const amount = Number(found[2]);
  return Number.isFinite(amount) && amount > 0 ? { before: found[1], amount } : null;
}

/** What paying yearly comes to against paying monthly, worked out from the two prices on the
 * card: "£4.92 a month, billed yearly. Save £24.88." The saving is only said when there is one,
 * and nothing at all when either price cannot be read. */
export function yearlyComparison(month: string, year: string): string | null {
  const monthly = amountOf(month);
  const yearly = amountOf(year);
  if (!monthly || !yearly || monthly.before !== yearly.before) return null;
  const money = (amount: number) => `${yearly.before}${amount.toFixed(2)}`;
  const saved = Math.round((monthly.amount * 12 - yearly.amount) * 100) / 100;
  return `${money(yearly.amount / 12)} a month, billed yearly.${saved > 0 ? ` Save ${money(saved)}.` : ''}`;
}

/** The chosen plan, opened out into what Continue will start: the plan, its price and how it is
 * billed. Only with the feel's motion on, where it grows out of the chosen card each time another
 * plan is picked (feel-account.css); the line beside Continue says the same in words either way,
 * and nothing here waits on the animation. */
function CheckoutSummary({ plan, price, interval, headline }: { plan: PlanCard; price: string; interval: Interval; headline: string }) {
  return (
    <div className="cloud-checkout-summary" data-from={plan.id === 'standard' ? 'start' : 'end'}>
      <p className="cloud-checkout-summary-kind">You are choosing</p>
      <p className="cloud-checkout-summary-plan"><b>{plan.name}</b> <span>{headline}</span></p>
      <Price words={price} />
      <p className="cloud-checkout-summary-note">{interval === 'month' ? 'Billed monthly' : 'Billed yearly'}. Payment is taken by Stripe on the next page, and you can change or cancel at any time.</p>
    </div>
  );
}

export function CheckoutStatus({ phase, account }: { phase: CheckoutPhase; account: Account }) {
  if (phase === 'idle') return null;
  const words = {
    confirming: 'Confirming your payment…',
    confirmed: `You’re on ${planName(account)}. Thanks for subscribing.`,
    slow: 'Your payment is still being confirmed. This page will show your new plan as soon as it is.',
    cancelled: 'Checkout was cancelled. Your plan hasn’t changed.',
  }[phase];
  const tone = ({ confirming: 'info', confirmed: 'ok', slow: 'warn', cancelled: 'info' } as const)[phase];
  return (
    <div className={`cloud-checkout-status cloud-checkout-${phase}`} aria-busy={phase === 'confirming' || undefined}>
      <Notice tone={tone} icon={phase === 'confirming' ? 'clock' : undefined}>{words}</Notice>
    </div>
  );
}

export function Billing({ account, busy, phase, consentVersion, onCheckout, onPortal, blocked, localFirst, error, api, workspaceId }: {
  account: Account;
  /** for the offers (add-ons, pass, packs) and the receipt; without them those cards are left out */
  api?: <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;
  workspaceId?: string;
  /** Why the last press of Continue did not open Checkout, in plain words; shown beside the button. */
  error?: string;
  /** Sell the local-first axes instead of storage. Read from the account's experience when left out. */
  localFirst?: boolean;
  busy: boolean;
  phase: CheckoutPhase;
  consentVersion: string;
  onCheckout: (plan: Paid, interval: Interval, consent: Consent) => void;
  /** opens the Stripe portal; 'cancel' opens it straight at cancelling (billing.one_click_cancel) */
  onPortal: (flow?: 'cancel') => void;
  blocked?: boolean;
}) {
  const [interval, setInterval] = useState<Interval>(DEFAULT_INTERVAL);
  const [consent, setConsent] = useState<Consent>(NO_CONSENT);
  // Defaults (docs/saas/11-ui-ux.md): the cheaper plan and Monthly start chosen, so continuing
  // without looking never costs more than meant; the button and hint name the plan and price.
  const [chosen, setChosen] = useState<Paid>(DEFAULT_PLAN);
  // which of the two portal buttons was pressed, so only that one says it is opening
  const [pressed, setPressed] = useState<'change' | 'invoices' | 'cancel' | null>(null);
  const paid = account.entitlement.plan !== 'free';
  // Each way to change plan is its own feature: with one off, it's gone from the page.
  const checkout = accountFlagOn('billing.checkout', account.features);
  const portal = accountFlagOn('billing.portal', account.features);
  // what the plan cards say (docs/research/worth-paying-for.md §7), each its own feature: off, the
  // cards read exactly as they did before
  const jobs = accountFlagOn('billing.plan_jobs', account.features);
  const anchor = accountFlagOn('billing.price_anchor', account.features);
  // cancelling happens in the portal, so the line saying how only shows where the portal is on
  const cancelTerms = portal && accountFlagOn('billing.cancel_terms', account.features);
  // one click to Stripe's own cancel step (UK DMCC); cancelling never deletes the library
  const oneClickCancel = portal && listedOn(account, 'billing.one_click_cancel');
  // after Checkout: syncing while Stripe settles, then what is now on (billing.purchase_celebration)
  const celebrate = listedOn(account, 'billing.purchase_celebration');
  const v3 = sellsV3(account);
  // A plan paused in Stripe's portal reads as Free until it starts again (flag `billing.pause`).
  // Starting it again, or cancelling it, is in the portal; another checkout would be a second
  // subscription, so the picker is not offered while the pause lasts.
  const pausedPlan = planPaused(account);
  const firstRoom = firstRoomFree(account);
  // cloud.offline_shell: checkout and the billing portal open on the server
  const offline = useNeedsConnection();
  const ready = consentComplete(consent) && Boolean(consentVersion) && !busy && !offline;
  // back from Stripe and not confirmed yet ('slow' is the same wait, a minute on): the payment may
  // already be made, so the way to start another one is not offered
  const confirming = phase === 'confirming' || phase === 'slow';
  // the server says when this site cannot start a payment at all (no Stripe key or prices)
  const open = checkoutAvailable(account);
  const local = localFirst ?? sellsLocalFirst(account);
  const includes = currentIncludes(account, local);
  const { prices, includeVat } = usePriceList(v3 ? 3 : 2);
  const PLANS = useMemo(() => planCards(prices, v3), [prices, v3]);
  const choice = PLANS.find((plan) => plan.id === chosen)!;
  const price = (plan: PlanCard) => (interval === 'month' ? plan.month : plan.year);
  const openPortal = (from: 'change' | 'invoices' | 'cancel') => { setPressed(from); onPortal(from === 'cancel' ? 'cancel' : undefined); };
  const intervalStrip = useRef<HTMLDivElement>(null);
  useSlidingIndicator(intervalStrip, '[aria-pressed="true"]');
  const upgraded = useUpgradeMoment(phase);
  const moving = useFeelMotion();
  const opening = (from: 'change' | 'invoices' | 'cancel') => busy && pressed === from;
  const receipt = useReceipt(api, workspaceId, celebrate && phase === 'confirmed');
  return (
    <div className="cloud-billing" data-stagger="auto">
      {celebrate && (phase === 'confirming' || phase === 'slow' || phase === 'confirmed')
        ? <PurchaseCelebration state={phase === 'confirmed' ? 'active' : 'syncing'} kind='plan' planLabel={planName(account)} receipt={receipt} />
        : <CheckoutStatus phase={phase} account={account} />}
      <BillingStandingNotice account={account} place="billing" busy={opening('change')} onPortal={() => openPortal('change')} />
      <SettingsCard
        id="cloud-plan"
        className="acct-plan-current"
        title="Your plan"
        about="What you are on now, and what it includes."
        actions={paid && portal && (
          <>
            <button type="button" className="primary" disabled={!!offline} aria-disabled={busy || undefined} aria-busy={opening('change') || undefined} onClick={() => { if (!busy) openPortal('change'); }}>{opening('change') ? 'Opening…' : 'Change plan'}</button>
            {oneClickCancel && <button type="button" disabled={!!offline} aria-disabled={busy || undefined} aria-busy={opening('cancel') || undefined} onClick={() => { if (!busy) openPortal('cancel'); }}>{opening('cancel') ? 'Opening…' : 'Cancel plan'}</button>}
          </>
        )}
      >
        <div className="acct-card-titles"><p className="acct-plan-name">{planName(account)}</p><Badge tone="accent">Current plan</Badge></div>
        {/* keyed by the upgrade, so the lines arrive and tick again when the new plan is confirmed */}
        {includes.length > 0 && <AxisList key={upgraded.round} axes={includes} cols draw />}
        {upgraded.playing && <Moment kind="equalizer" onDone={upgraded.done} />}
        {paid
          ? portal && <p className="acct-plan-foot">{local
            ? 'Upgrades start straight away and are prorated. Downgrades start at the end of the period, and your music and mixes stay exactly as they are.'
            : 'Upgrades start straight away and are prorated. Downgrades start at the end of the period; a library bigger than the new plan stays playable and nothing is deleted. Finished exports are kept for the new plan’s time, counted from the day it starts.'}</p>
          : checkout && open && !pausedPlan && <p className="acct-plan-foot">Upgrade whenever you like. You can change or cancel at any time.</p>}
        {paid && oneClickCancel && <p className="acct-plan-foot" data-testid="cancel-keeps-library">Cancel plan takes you to one confirmation in Stripe. Your plan runs to the end of the period you paid for, then you’re on Free, and nothing in your library is deleted.</p>}
        {overSoftCap(account) && <p className="acct-plan-foot" data-testid="library-soft-cap">{`Your library holds ${countOf(account.usage!.library!.songs, 'song')}, more than the ${countOf(account.usage!.library!.soft_cap, 'song')} ${planName(account)} is made for. Everything still plays and nothing is removed; a very large library can make some pages slower.`}</p>}
        {offline && <p className="needs-connection">{offline}</p>}
      </SettingsCard>
      {hasMeters(account) && (
        <SettingsCard id="cloud-usage" title="Usage" about="What you have used so far, and when each allowance starts again.">
          <Meters account={account} />
        </SettingsCard>
      )}
      {(paid || pausedPlan) && portal && (
        <SettingsCard
          id="cloud-payments"
          className="cloud-plan-note"
          title="Payment and invoices"
          about="Your card, receipts and invoices are kept in the secure Stripe billing portal. Cancelling is there too."
          actions={<button type="button" disabled={!!offline} aria-disabled={busy || undefined} aria-busy={opening('invoices') || undefined} onClick={() => { if (!busy) openPortal('invoices'); }}>{opening('invoices') ? 'Opening…' : 'Open billing portal'}</button>}
        />
      )}
      <BillingOffers account={account} api={api} workspaceId={workspaceId} offline={offline || undefined} />
      {!paid && checkout && !confirming && !pausedPlan && (
        <SettingsCard
          id="cloud-upgrade"
          title="Upgrade your plan"
          about={open ? 'Pick a plan, then continue to secure checkout.' : 'What each plan adds.'}
          actions={(
            <div className="cloud-interval" role="group" aria-label="Billing interval" ref={intervalStrip} data-indicator-shape="fill">
              {/* first, so the moving fill is painted under the two words, not over them */}
              <span className={INDICATOR_CLASS} aria-hidden="true" />
              <button type="button" aria-pressed={interval === 'month'} onClick={() => setInterval('month')}>Monthly</button>
              <button type="button" aria-pressed={interval === 'year'} onClick={() => setInterval('year')}>Annual</button>
            </div>
          )}
        >
          {/* a site that cannot start a payment shows the plans to read, with nothing to choose */}
          <div className="cloud-plan-grid" role={open ? 'radiogroup' : 'group'} aria-label={open ? 'Plan' : 'Plans'} data-info={!open || undefined}>
            {PLANS.map((plan) => (
              <label key={plan.id} className={`cloud-plan-card ${plan.featured ? 'featured' : ''}`} data-chosen={(open && chosen === plan.id) || undefined} data-lift="" data-glow="">
                <span className="cloud-plan-pick">
                  {open && <input type="radio" name="cloud-plan" value={plan.id} checked={chosen === plan.id} onChange={() => setChosen(plan.id)} />}
                  <span className="cloud-plan-title">{plan.name}</span>
                  <span className="cloud-plan-kind">{local || v3 ? copyFor(plan.id, account).eyebrow : plan.featured ? 'Most room to play' : 'For your growing library'}</span>
                </span>
                <Price words={price(plan)} day={anchor && interval === 'month' ? perDayWords(prices[plan.id]) : null} />
                {interval === 'year' && yearlyComparison(plan.month, plan.year) && <p className="cloud-price-note">{yearlyComparison(plan.month, plan.year)}</p>}
                {anchor && sellsRooms(plan.id, account, local) && <p className="cloud-price-anchor">{PREMIUM_ANCHOR}</p>}
                {local
                  ? <LocalFirstPlan plan={plan.id} account={account} jobs={jobs} />
                  : <HostedPlan plan={plan} account={account} jobs={jobs} />}
                {firstRoom && sellsRooms(plan.id, account, local) && <p className="cloud-plan-first-room">{FIRST_ROOM_FREE}</p>}
              </label>
            ))}
          </div>
          {/* only when Stripe reports every price as tax inclusive (billing.live_prices) */}
          {includeVat && <p className="cloud-hint" data-testid="prices-include-vat">{PRICES_INCLUDE_VAT}</p>}
          {jobs && <p className="cloud-plan-shared" data-testid="every-plan"><b>Every plan includes</b> {everyPlanIncludes(account)}</p>}
          {open ? (
            <>
              {moving && <CheckoutSummary key={chosen} plan={choice} price={price(choice)} interval={interval} headline={planHeadline(choice, account, local, jobs)} />}
              <ConsentForm consent={consent} onChange={setConsent} version={consentVersion} />
              <div className="acct-plans-head">
                {/* why the last press did not open Checkout is said here, beside the button */}
                {error && !busy
                  ? <p className="cloud-hint cloud-inline-error" role="alert">{error}</p>
                  : <p className="cloud-hint" role="status">{busy && consentComplete(consent) ? 'Opening secure checkout…' : consentComplete(consent) ? `${choice.name}, ${price(choice)}. Payment is taken by Stripe.` : 'Tick all three boxes to continue.'}</p>}
                <button type="button" className="primary" disabled={!ready} aria-busy={(busy && consentComplete(consent)) || undefined} onClick={() => onCheckout(chosen, interval, consent)}>{busy && consentComplete(consent) ? 'Opening checkout…' : `Continue with ${choice.name}`}</button>
              </div>
              {cancelTerms && <p className="cloud-hint cloud-cancel-terms" data-testid="cancel-terms">{CANCEL_TERMS}</p>}
              {offline && <p className="needs-connection">{offline}</p>}
            </>
          ) : <p className="cloud-hint" data-testid="upgrades-not-open">{UPGRADES_NOT_OPEN}</p>}
        </SettingsCard>
      )}
      {/* a paused plan is not upgraded: it starts again, in the portal, and the same hold lifts */}
      {blocked && !local && !pausedPlan && (paid ? portal : checkout) && <p className="cloud-hint">Upgrading lifts the pause on uploads and exports as soon as your new plan is confirmed.</p>}
      {blocked && !local && pausedPlan && portal && <p className="cloud-hint">Uploads and exports open again as soon as your plan has started again.</p>}
    </div>
  );
}

// The upgrade moment plays once per page load, so coming back to Plan & billing later is calm.
let upgradeCelebrated = false;

/** The upgrade moment (ADR-0477): when the return from Stripe really reports the plan confirmed
 * (useCheckoutReturn only says 'confirmed' after the server's entitlement changed), the current plan
 * card gets one equalizer burst and its lines arrive and tick again. Nothing plays while the
 * payment is still being confirmed or when it was cancelled. No buzz: the return from Stripe is a
 * redirect, not a press, so a phone refuses to vibrate here (feel/haptics.ts), and saving one for
 * a later press would buzz for something else. */
function useUpgradeMoment(phase: CheckoutPhase) {
  const [round, setRound] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (phase !== 'confirmed' || upgradeCelebrated) return;
    upgradeCelebrated = true;
    setRound((value) => value + 1);
    setPlaying(true);
  }, [phase]);
  return { round, playing, done: () => setPlaying(false) };
}
