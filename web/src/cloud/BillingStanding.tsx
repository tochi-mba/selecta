import { useState } from 'react';
import { accountFlagOn } from '../flags';
import { supportHref } from '../support';
import { dateWords } from '../ui/format';
import type { Account, BillingStanding } from './api';
import { Notice } from './AccountLayout';

// A failed renewal, a cancellation, a payment the bank wants confirmed and the drop to Free, said
// calmly in the app shell and on Billing (docs/engineering/paying-customer-audit.md, gap 1). The
// server decides the moment (billing/standing.py); this only words it. Dismissing hides that one
// event in this browser for good; a new event (a new state or date) has a new key and shows again.

export const STANDING_FLAG = 'billing.standing';
/** Pausing a plan in the Stripe portal (docs/saas/08-billing.md §8.8). Off, a paused plan is said
 * nowhere, as before there was a pause. */
export const PAUSE_FLAG = 'billing.pause';
// Holds only numbers (fingerprints), under a name that says nothing about what they stand for.
const DISMISSED = 'selecta.notices.hidden';

/** A one-way fingerprint of an event key (32-bit FNV-1a, hex): enough to tell events apart in
 * one browser, and nothing about the billing event itself is ever kept in storage. */
export function fingerprint(key: string): string {
  let hash = 0x811c9dc5;
  for (let index = 0; index < key.length; index += 1) {
    hash ^= key.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return `f${hash.toString(16).padStart(8, '0')}`;
}

/** Fingerprints of dismissed events. Anything else stored there (an older format) counts as not
 * dismissed, so that notice simply shows once more. */
function dismissedPrints(): string[] {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(DISMISSED) ?? '[]');
    if (!Array.isArray(kept)) return [];
    // Rebuilt from numbers, so nothing read back is ever written again as it was read.
    return kept
      .filter((print): print is string => typeof print === 'string' && /^f[0-9a-f]{8}$/.test(print))
      .map((print) => `f${Number.parseInt(print.slice(1), 16).toString(16).padStart(8, '0')}`);
  } catch {
    return [];
  }
}

function dismiss(key: string) {
  const print = fingerprint(key);
  const keep = dismissedPrints().filter((kept) => kept !== print).slice(-19);
  try {
    localStorage.setItem(DISMISSED, JSON.stringify([...keep, print]));
  } catch {
    // storage refused (private browsing, full): it stays hidden for this visit only
  }
}

/** The words for one billing moment, with the date in the reader's own time zone. */
export function standingWords(standing: BillingStanding, timeZone?: string): { text: string; tone: 'warn' | 'info'; action: string | null } | null {
  const plan = standing.plan_label;
  const date = standing.at ? dateWords(standing.at, { timeZone }) : null;
  switch (standing.state) {
    case 'payment_failed':
      return { tone: 'warn', action: 'Update card', text: date
        ? `We couldn’t take your last payment. Your ${plan} plan stays until ${date}. Update your card to keep it.`
        : `We couldn’t take your last payment. Update your card to keep your ${plan} plan.` };
    case 'action_required':
      return { tone: 'warn', action: 'Confirm payment', text: date
        ? `Your bank wants you to confirm your last payment. Your ${plan} plan stays until ${date}. Confirm it to keep the plan.`
        : `Your bank wants you to confirm your payment for ${plan}. Your plan starts once it is confirmed.` };
    case 'cancelling':
      return { tone: 'info', action: 'Keep my plan', text: date
        ? `Your ${plan} plan ends on ${date}. After that you’re on Free.`
        : `Your ${plan} plan is cancelled. After it ends you’re on Free.` };
    case 'ended_payment_failed':
      return { tone: 'info', action: null, text: date
        ? `Your ${plan} plan ended on ${date} because payment failed. Your music and mixes are still here.`
        : `Your ${plan} plan ended because payment failed. Your music and mixes are still here.` };
    case 'pausing': {
      // chosen in the portal, not started: the plan runs as it is until then (T-20261129-3f80)
      const back = standing.resumes_at ? dateWords(standing.resumes_at, { timeZone }) : null;
      return { tone: 'info', action: 'Remove the pause', text: date && back
        ? `Your ${plan} plan pauses on ${date} and starts again on ${back}.`
        : date ? `Your ${plan} plan pauses on ${date}.` : `Your ${plan} plan is set to pause.` };
    }
    case 'paused':
      // a paused plan does not renew; Stripe starts it again after the length chosen in the portal
      return { tone: 'info', action: 'Start it again', text: date
        ? `Your ${plan} plan has been paused since ${date} and won’t renew while it is. You’re on Free until it starts again. Your music and mixes are still here.`
        : `Your ${plan} plan is paused and won’t renew while it is. You’re on Free until it starts again. Your music and mixes are still here.` };
    default:
      return null; // a moment a newer server names and this page does not know: say nothing
  }
}

/** The notice, or nothing: with `billing.standing` off, with no moment, or once dismissed. */
export function BillingStandingNotice({ account, onPortal, busy, place }: {
  account: Account;
  onPortal: () => void;
  busy?: boolean;
  /** `shell` is the banner slot above every page; `billing` is the top of Plan & billing. */
  place: 'shell' | 'billing';
}) {
  const standing = account.billing?.standing ?? null;
  const [hidden, setHidden] = useState(() => dismissedPrints());
  if (!standing || !accountFlagOn(STANDING_FLAG, account.features) || hidden.includes(fingerprint(standing.key))) return null;
  if ((standing.state === 'paused' || standing.state === 'pausing') && !accountFlagOn(PAUSE_FLAG, account.features)) return null;
  // a pause still to come changes nothing yet, so only Plan & billing says it, not every page
  if (standing.state === 'pausing' && place !== 'billing') return null;
  const words = standingWords(standing);
  if (!words) return null;
  const manager = standing.can_manage !== false;
  const portal = accountFlagOn('billing.portal', account.features);
  const fix = words.action && manager && portal && (
    <button type="button" className={place === 'billing' ? 'primary' : undefined} aria-busy={busy || undefined} aria-disabled={busy || undefined} onClick={() => { if (!busy) onPortal(); }}>
      {busy ? 'Opening…' : words.action}
    </button>
  );
  const close = () => { dismiss(standing.key); setHidden(dismissedPrints().concat(fingerprint(standing.key))); };
  return (
    <div className="cloud-billing-standing" data-state={standing.state} data-place={place}>
      <Notice tone={words.tone} role={words.tone === 'warn' ? 'alert' : 'status'} action={(
        <span className="cloud-billing-standing-actions">
          {fix}
          {words.tone === 'warn' && <a className="button quiet" href={supportHref('A billing question', undefined)}>Contact support</a>}
          <button type="button" className="quiet" onClick={close}>Dismiss</button>
        </span>
      )}>
        <p>{words.text}</p>
        {words.action && !manager && <p className="hint">The workspace owner can update the payment details.</p>}
      </Notice>
    </div>
  );
}
