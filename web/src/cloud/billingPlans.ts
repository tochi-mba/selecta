import { accountFlagOn, type FlagId } from '../flags';
import type { Account } from './api';
import { TRIAL_LOCKER } from './prices';

// Plan catalogue v3 on Plan and billing (flag `billing.plans_v3`, src/selecta/billing/plans.py):
// Plus and Pro, in words only. The numbers are the catalogue's (billingPlans.test.ts reads that
// file, so a plan that changes them fails there). Nothing is sold by a "was" price, and every fee
// is in the price shown.

export type Paid = 'standard' | 'premium';
export type Axis = { name: string; words: string; flag?: FlagId };
export type PlanCopy = { headline: string; eyebrow: string; axes: Axis[] };

/** On for this account and named as on by the server. Every surface of plan catalogue v3 and its extras asks this, so a page
 * whose account says nothing of a flag (an older server, a test's partial account) is unchanged. */
export function listedOn(account: Pick<Account, 'features'>, id: FlagId): boolean {
  return accountFlagOn(id, account.features) && account.features?.[id] === true;
}

/** Whether this account's plan cards are v3: the flag is on for it, or it is already on a v3 plan. */
export function sellsV3(account: Pick<Account, 'features' | 'entitlement'>): boolean {
  return listedOn(account, 'billing.plans_v3') || (account.entitlement?.plan_version ?? 0) >= 3;
}

/* Each line is drawn as its bold name then its words, so the words never start with the name. */
export const V3_PLANS: Record<Paid, PlanCopy> = {
  standard: {
    headline: 'Two Hangout Rooms a month, and more of Lucy',
    eyebrow: 'For everyday mixing and small parties',
    axes: [
      { name: 'Rooms', words: 'Two Hangout Rooms a month, each for up to 15 guests and 4 hours: QR requests, upvotes, love and blend taps, and a recap.', flag: 'rooms' },
      { name: 'Lucy', words: 'Standard: more of Lucy than Free.', flag: 'lucy' },
      { name: 'Discovery', words: 'Scheduled discovery sweeps for new links between your songs.' },
      { name: 'Devices', words: 'Sign in on up to 10 devices and play on one at a time.', flag: 'devices' },
    ],
  },
  premium: {
    headline: 'Party Rooms and Lucy Advanced',
    eyebrow: 'For hosting the big night',
    axes: [
      { name: 'Rooms', words: 'Party Rooms with no monthly limit, each for up to 100 guests and 12 hours.', flag: 'rooms' },
      { name: 'Room extras', words: 'The TV stage, voting rounds, the live Vibe Pulse, dedications, saved host presets, and Lucy weaving requests into the mix.', flag: 'rooms' },
      { name: 'Lucy', words: 'Advanced: the most of Lucy of any plan.', flag: 'lucy' },
      { name: 'Discovery', words: 'Larger scheduled discovery sweeps.' },
      { name: 'Devices', words: 'Sign in on up to 10 devices and play on one at a time.', flag: 'devices' },
    ],
  },
};

/** The job each v3 plan does, as its card's headline (flag `billing.plan_jobs`). */
export const V3_JOBS: Record<Paid, string> = {
  standard: 'Your own DJ, and two parties a month',
  premium: 'Host the big night: guests request, you stay in charge',
};

/** What a v3 card says about storage to an account with the hosted grant: the trial locker, and
 * that more is an add-on, never a bundled amount. */
export const V3_STORAGE = `${TRIAL_LOCKER.gb} GB trial locker`;
export const V3_STORAGE_ABOUT = `${TRIAL_LOCKER.exports} Cloud exports a month. More room is a Cloud storage add-on, from 100 GB.`;
