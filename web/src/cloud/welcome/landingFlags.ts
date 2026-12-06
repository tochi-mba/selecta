import { useEffect, useSyncExternalStore } from 'react';
import { flagOn, onFlagsChange, REGISTRY, type FlagId } from '../../flags';
import { apiOrigin } from '../api';

/** The landing page's features, for a visitor nobody has signed in as.
 *
 * Every other Cloud feature is decided per account and arrives with the account (flags.ts
 * setAccountFeatures). A visitor has no account, so until now a flag could not be off for them at
 * all. These few are decided by the build alone, and the Cloud service says its answer on
 * `GET /api/status` (src/selecta/flags/signed_out.py), the same open request that tells the page
 * it is on Cloud. tests/test_flags_signed_out.py keeps this list and the service's in step.
 *
 * The rule: until the service has answered, every landing feature is off, so the page is the one
 * it was before any of them existed and a feature that is off never flashes into view. CloudRoot
 * asks as soon as it mounts, before the sign-in check, so the answer is normally here by the time
 * the landing page is drawn. A service that answers without them (an older one), or cannot be
 * reached, leaves each at its registry default, which is what that service's build has.
 *
 * `billing.live_prices` is the one that is not a part of the page: it says whether the prices
 * shown are read from Stripe (cloud/livePrices.ts), on the landing page and on the plan cards.
 */
export const LANDING_FLAGS = ['cloud.welcome_jobs', 'cloud.try_blend', 'cloud.welcome_prices', 'cloud.welcome_durability', 'cloud.welcome_promises', 'cloud.welcome_stage', 'cloud.welcome_lucy', 'cloud.welcome_plans_dual', 'cloud.welcome_storage_addons', 'cloud.welcome_party_pass', 'billing.live_prices'] as const satisfies readonly FlagId[];
export type LandingFlag = (typeof LANDING_FLAGS)[number];

/** How long the status request may take before the registry defaults are used instead. */
export const STATUS_WAIT_MS = 4000;

type Answers = Readonly<Record<string, boolean>>;
type Heard = { answers: Answers } | null;

let heard: Heard = null;
let asking: Promise<void> | null = null;
const listeners = new Set<() => void>();

const DEFAULTS: Answers = Object.fromEntries(LANDING_FLAGS.map((id) => [id, (REGISTRY[id] as { default?: boolean }).default !== false]));

function settle(answers: Answers) {
  heard = { answers };
  for (const listener of listeners) listener();
}

/** What the service said, with the registry default for any flag it did not name. */
export function landingAnswers(said: unknown): Answers {
  const flags = said && typeof said === 'object' ? said as Record<string, unknown> : {};
  return Object.fromEntries(LANDING_FLAGS.map((id) => [id, typeof flags[id] === 'boolean' ? flags[id] as boolean : DEFAULTS[id]]));
}

/** Ask the service once per page load. Never rejects: a service that cannot be heard settles on
 * the registry defaults. */
export function askLandingFlags(get: typeof fetch | undefined = typeof fetch === 'undefined' ? undefined : fetch): Promise<void> {
  if (heard) return Promise.resolve();
  if (asking) return asking;
  if (!get) {
    settle(DEFAULTS);
    return Promise.resolve();
  }
  const stop = typeof AbortController === 'undefined' ? null : new AbortController();
  const limit = setTimeout(() => stop?.abort(), STATUS_WAIT_MS);
  asking = Promise.resolve()
    .then(() => get(`${apiOrigin}/api/status`, { signal: stop?.signal }))
    .then(async (response) => (response.ok ? (await response.json() as { flags?: unknown }).flags : undefined))
    .catch(() => undefined) // no answer: the built-in landing defaults are settled below
    .then((flags) => {
      clearTimeout(limit);
      // a test or a newer answer may have settled it while this one was on its way
      if (!heard) settle(landingAnswers(flags));
    });
  return asking;
}

/** Set (or with null, forget) the answer without asking the service: for tests and harnesses. */
export function setLandingFlags(answers: Partial<Record<LandingFlag, boolean>> | null) {
  asking = null;
  if (answers === null) {
    heard = null;
    for (const listener of listeners) listener();
    return;
  }
  settle(landingAnswers(answers));
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const off = onFlagsChange(listener);
  return () => {
    listeners.delete(listener);
    off();
  };
}

/** On only once the service has said so, and never when the one flag read says no. */
export function landingFlagOn(id: LandingFlag): boolean {
  return heard?.answers[id] === true && flagOn(id);
}

const snapshot = () => LANDING_FLAGS.map((id) => (landingFlagOn(id) ? '1' : '0')).join('');

/** The landing flags, kept current; asks the service on first use. */
export function useLandingFlags(): (id: LandingFlag) => boolean {
  useSyncExternalStore(subscribe, snapshot, snapshot);
  useEffect(() => { void askLandingFlags(); }, []);
  return landingFlagOn;
}
