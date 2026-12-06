import { useEffect, useState } from 'react';
import { accountFlagOn } from '../flags';
import { Account, bytes, CloudError, idempotencyKey } from './api';
import { SettingsCard } from './AccountLayout';
import { listedOn } from './billingPlans';
import { ConsentForm } from './BillingConsent';
import { Consent, consentComplete, NO_CONSENT } from './checkout';
import { formatPence, LUCY_PACK_OFFERS, PARTY_PASS, STORAGE_ADDONS, TRIAL_LOCKER, yearlySavingPence, type StorageAddonId } from './prices';
import { receiptDate } from './PurchaseCelebration';

// What Plan and billing sells beside the plans (PR #210 Phase 6), each its own card and its own
// flag, and each card gone until the server says it is on sale here:
// - Cloud storage add-ons (billing.storage_addons): only for accounts with the hosted grant.
// - The Party Night Pass (billing.party_pass): on Free or Plus, one Pro room within 24 hours.
// - Lucy packs (billing.lucy_packs): Boost and Marathon on the existing prepaid path.
// Every price shown is the whole price: no fee is added later.

type Api = <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;
type Interval = 'month' | 'year';

type AddonView = {
  available: boolean;
  reason: string | null;
  addons: { id: StorageAddonId; label: string; month: number; year: number; yearly_saving: number; on_sale: Record<Interval, boolean> }[];
  current: { id: StorageAddonId; label: string; interval: Interval } | null;
};
type PassView = {
  available: boolean;
  reason: string | null;
  consent_version: string;
  price: number;
  hours: number;
  pass: { state: 'ready' | 'in_use' | 'used' | 'expired'; expires_at: number } | null;
};
type PacksView = {
  available: boolean;
  reason: string | null;
  consent_version: string | null;
  /** `price`: Stripe's amount once the service read it, else the built-in one (T-20261130-f0dc). */
  catalogue: { price_id: string; units: number; label: string; price?: number | null }[];
};

/** Read one offer's state once; null until read, and null for good when it cannot be read. */
function useOffer<T>(api: Api, workspaceId: string, path: string, on: boolean, round = 0): T | null {
  const [said, setSaid] = useState<T | null>(null);
  useEffect(() => {
    if (!on) { setSaid(null); return undefined; }
    let live = true;
    api<T>(path, undefined, workspaceId).then((value) => { if (live) setSaid(value); }, () => undefined);
    return () => { live = false; };
  }, [api, workspaceId, path, on, round]);
  useEffect(() => { setSaid(null); }, [workspaceId, path]);
  return on ? said : null;
}

function problemWords(problem: unknown): string {
  if (problem instanceof CloudError && problem.message) return problem.message;
  const record = problem as { detail?: { message?: string }; payload?: { detail?: { message?: string } }; message?: string } | null;
  return record?.detail?.message ?? record?.payload?.detail?.message ?? (record?.message || 'That didn’t go through. Try again in a moment.');
}

export function StorageAddons({ account, api, workspaceId, offline }: { account: Account; api: Api; workspaceId: string; offline?: string }) {
  const on = listedOn(account, 'billing.storage_addons') && accountFlagOn('cloud.hosted_media', account.features);
  const [round, setRound] = useState(0);
  const view = useOffer<AddonView>(api, workspaceId, '/billing/storage-addon', on, round);
  const [interval, setInterval] = useState<Interval>('month');
  const [chosen, setChosen] = useState<StorageAddonId>('storage_100');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [confirmRemove, setConfirmRemove] = useState(false);
  // nothing on sale here, or a plan that bundles its storage: the card is not drawn at all
  if (!view || view.reason === 'addons_not_configured' || view.reason === 'storage_comes_with_plan') return null;
  const change = async (method: 'PUT' | 'DELETE') => {
    setBusy(true); setProblem('');
    try {
      await api('/billing/storage-addon', {
        method, headers: { 'Idempotency-Key': idempotencyKey() },
        ...(method === 'PUT' ? { body: JSON.stringify({ addon: chosen, interval }) } : {}),
      }, workspaceId);
      setConfirmRemove(false);
      setRound((value) => value + 1);
    } catch (error) {
      setProblem(problemWords(error));
    } finally {
      setBusy(false);
    }
  };
  const current = view.current;
  const catalog = view.addons?.length
    ? view.addons.map((addon) => ({ id: addon.id, label: addon.label, monthPence: addon.month, yearPence: addon.year, onSale: addon.on_sale }))
    : STORAGE_ADDONS.map((addon) => ({ id: addon.id, label: addon.label, monthPence: addon.monthPence, yearPence: addon.yearPence, onSale: { month: true, year: true } }));
  const pick = catalog.find((addon) => addon.id === chosen) ?? catalog[0]!;
  const pickOnSale = pick.onSale?.[interval] !== false;
  const price = interval === 'month' ? pick.monthPence : pick.yearPence;
  return (
    <SettingsCard id="cloud-storage-addons" title="Cloud storage add-on" about={`Your plan has a ${TRIAL_LOCKER.gb} GB trial locker with ${TRIAL_LOCKER.exports} Cloud exports a month. Add more room on the same subscription; every change is prorated.`}>
      <div className="cloud-interval" role="group" aria-label="Add-on billing interval">
        <button type="button" aria-pressed={interval === 'month'} onClick={() => setInterval('month')}>Monthly</button>
        <button type="button" aria-pressed={interval === 'year'} onClick={() => setInterval('year')}>Annual</button>
      </div>
      <div className="cloud-offer-grid" role="radiogroup" aria-label="Storage add-on">
        {catalog.map((addon) => {
          const saving = yearlySavingPence(addon.monthPence, addon.yearPence);
          const availableHere = view.available && addon.onSale?.[interval] !== false;
          return (
            <label key={addon.id} data-chosen={chosen === addon.id || undefined}>
              <input type="radio" name="cloud-storage-addon" value={addon.id} checked={chosen === addon.id} onChange={() => setChosen(addon.id)} disabled={!availableHere} />
              <b>{addon.label}</b>
              <p className="cloud-offer-price">{interval === 'month' ? `${formatPence(addon.monthPence)} / month` : `${formatPence(addon.yearPence)} / year`}</p>
              {interval === 'year' && saving > 0 && <p>{`Save ${formatPence(saving)} on twelve monthly payments.`}</p>}
              {current?.id === addon.id && <p>Your add-on now</p>}
            </label>
          );
        })}
      </div>
      <div className="cloud-offer-foot">
        <p role="status">{problem || (view.reason === 'paid_plan_required'
          ? 'Storage add-ons go on a Plus or Pro plan.'
          : current ? `You have ${current.label}. Removing it deletes nothing: songs over ${TRIAL_LOCKER.gb} GB stay playable and uploads pause.` : `${pick.label}, ${formatPence(price)} ${interval === 'month' ? 'a month' : 'a year'}, added to your plan’s bill.`)}</p>
        {view.available && (
          <span>
            {current && (confirmRemove ? (
              <>
                <button type="button" className="danger" disabled={busy || !!offline} aria-busy={busy || undefined} onClick={() => void change('DELETE')}>Confirm remove</button>
                {' '}
                <button type="button" disabled={busy} onClick={() => setConfirmRemove(false)}>Cancel</button>
              </>
            ) : (
              <button type="button" disabled={busy || !!offline} onClick={() => setConfirmRemove(true)}>Remove add-on</button>
            ))}
            {' '}
            <button type="button" className="primary" disabled={busy || !!offline || !pickOnSale || (current?.id === chosen && current.interval === interval)} aria-busy={busy || undefined} onClick={() => void change('PUT')}>{current ? `Switch to ${pick.label}` : `Add ${pick.label}`}</button>
          </span>
        )}
      </div>
      <p className="cloud-offer-note">{`Your storage now: ${bytes(account.usage?.storage.limit_bytes ?? account.entitlement.storage_limit_bytes)}.`}</p>
    </SettingsCard>
  );
}

export function PartyPassCard({ account, api, workspaceId, offline }: { account: Account; api: Api; workspaceId: string; offline?: string }) {
  const on = listedOn(account, 'billing.party_pass');
  const view = useOffer<PassView>(api, workspaceId, '/billing/party-pass', on);
  const [consent, setConsent] = useState<Consent>(NO_CONSENT);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  if (!view || view.reason === 'pass_not_configured' || view.reason === 'pass_not_needed') return null;
  const held = view.pass;
  const buy = async () => {
    setBusy(true); setProblem('');
    try {
      const result = await api<{ url: string }>('/billing/party-pass/checkout', {
        method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() },
        body: JSON.stringify({ consent_version: view.consent_version, accepted_terms: consent.terms, requested_immediate_access: consent.immediate, acknowledged_cancellation_right: consent.cancellation }),
      }, workspaceId);
      window.location.assign(result.url);
    } catch (error) {
      setProblem(problemWords(error));
      setBusy(false);
    }
  };
  return (
    <SettingsCard id="cloud-party-pass" title="Party Night Pass" badge={formatPence(view.price)}
      about={`One room on Pro’s terms for a night: up to ${PARTY_PASS.guests} guests for up to ${PARTY_PASS.roomHours} hours, with the TV stage, voting rounds and every Pro room feature. Open it within ${view.hours} hours of buying; once open, it runs its full length.`}>
      {held?.state === 'ready' && <p className="cloud-offer-note" role="status">{`Your pass is ready. Open your room from Listen by ${receiptDate(held.expires_at)}.`}</p>}
      {held?.state === 'in_use' && <p className="cloud-offer-note" role="status">Your Pro room is open now.</p>}
      {view.available && (
        <>
          <ConsentForm consent={consent} onChange={setConsent} version={view.consent_version} legend="Before buying"
            about="UK law gives you 14 days to cancel a purchase of digital content. If you ask for the pass to start now, you can use it straight away, and you lose that right once you open the room. Tick each box to agree." />
          <div className="cloud-offer-foot">
            <p role="status">{problem || (consentComplete(consent) ? `Party Night Pass, ${formatPence(view.price)} once. Payment is taken by Stripe.` : 'Tick all three boxes to continue.')}</p>
            <button type="button" className="primary" disabled={!consentComplete(consent) || busy || !!offline} aria-busy={busy || undefined} onClick={() => void buy()}>{busy ? 'Opening checkout…' : `Buy for ${formatPence(view.price)}`}</button>
          </div>
        </>
      )}
    </SettingsCard>
  );
}

/** The price Plan and billing prints for a pack: the server's (Stripe's once read), else the
 * built-in one by its name in the server's catalogue. */
function packPrice(pack: { label: string; price?: number | null }): number | null {
  if (typeof pack.price === 'number' && Number.isInteger(pack.price) && pack.price > 0) return pack.price;
  return LUCY_PACK_OFFERS.find((offer) => offer.label.toLowerCase() === pack.label.trim().toLowerCase())?.pence ?? null;
}

export function LucyPacksCard({ account, api, workspaceId, offline }: { account: Account; api: Api; workspaceId: string; offline?: string }) {
  const on = listedOn(account, 'billing.lucy_packs');
  const view = useOffer<PacksView>(api, workspaceId, '/billing/lucy-packs', on);
  const [chosen, setChosen] = useState('');
  const [terms, setTerms] = useState(false);
  const [expiry, setExpiry] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  // only packs whose whole price this page can say are offered, so no amount is left unsaid
  const priced = (view?.catalogue ?? []).filter((pack) => packPrice(pack) !== null);
  if (!view || view.reason === 'packs_not_configured' || priced.length === 0) return null;
  const pick = priced.find((pack) => pack.price_id === chosen) ?? priced[0];
  const buy = async () => {
    setBusy(true); setProblem('');
    try {
      const result = await api<{ url: string }>('/billing/lucy-packs/checkout', {
        method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() },
        body: JSON.stringify({ price_id: pick.price_id, consent_version: view.consent_version, accepted_terms: terms, acknowledged_expiry_and_refunds: expiry }),
      }, workspaceId);
      window.location.assign(result.url);
    } catch (error) {
      setProblem(problemWords(error));
      setBusy(false);
    }
  };
  return (
    <SettingsCard id="cloud-lucy-packs" title="Lucy packs" about="Extra Lucy for a busy week, used only once your weekly share is spent and you say yes for that week.">
      <div className="cloud-offer-grid" role="radiogroup" aria-label="Lucy pack">
        {priced.map((pack) => (
          <label key={pack.price_id} data-chosen={pick.price_id === pack.price_id || undefined}>
            <input type="radio" name="cloud-lucy-pack" value={pack.price_id} checked={pick.price_id === pack.price_id} onChange={() => setChosen(pack.price_id)} disabled={!view.available} />
            <b>{pack.label}</b>
            <p className="cloud-offer-price">{`${formatPence(packPrice(pack)!)} once`}</p>
          </label>
        ))}
      </div>
      {view.available ? (
        <>
          <fieldset className="cloud-legal">
            <legend><h3>Before buying</h3></legend>
            <label><input type="checkbox" checked={terms} onChange={(event) => setTerms(event.target.checked)} /> I agree to the terms for extra usage.</label>
            <label><input type="checkbox" checked={expiry} onChange={(event) => setExpiry(event.target.checked)} /> I understand a pack lasts 12 months, isn’t refunded if I cancel my plan, and can be refunded within 14 days if none of it is used.</label>
          </fieldset>
          <div className="cloud-offer-foot">
            <p role="status">{problem || `${pick.label}, ${formatPence(packPrice(pick)!)} once. Payment is taken by Stripe.`}</p>
            <button type="button" className="primary" disabled={!terms || !expiry || busy || !!offline} aria-busy={busy || undefined} onClick={() => void buy()}>{busy ? 'Opening checkout…' : `Buy ${pick.label}`}</button>
          </div>
        </>
      ) : <p className="cloud-offer-note">{view.reason === 'paid_plan_required' ? 'Lucy packs go on a Plus or Pro plan.' : 'You’ve bought the most packs a month allows. You can buy another next month.'}</p>}
    </SettingsCard>
  );
}

/** Every offer card this account may see, in the order Plan and billing shows them. */
export function BillingOffers(props: { account: Account; api?: Api; workspaceId?: string; offline?: string }) {
  const { api, workspaceId } = props;
  if (!api || !workspaceId) return null;
  const shared = { ...props, api, workspaceId };
  return (
    <>
      <StorageAddons {...shared} />
      <PartyPassCard {...shared} />
      <LucyPacksCard {...shared} />
    </>
  );
}
