// Licensing settings (ADR-0449): how long play logs are kept (the owner decides), the business
// terms acceptance, and the owner's one-off licence grace extension. Behind `business.licensing`.

import { errorText } from '../../errors';
import { FormEvent, ReactNode, useState } from 'react';
import { DrawnTick, useMotionOn } from '../../views/feelPieces';
import { EXPORT_COPY as COPY } from '../copy/console';
import { businessOn, useBusiness } from '../context';
import { dayWords } from '../time';
import type { TermsAccess, Venue } from '../types';
import { useLoad } from '../venue/useVenue';

export function RetentionCard() {
  const { org, client } = useBusiness();
  const on = businessOn(org.features, 'business.licensing');
  const kept = useLoad(() => (on ? client.playLogRetention() : Promise.resolve(null)), [client, on]);
  const [days, setDays] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  // A save that lands draws a tick beside its words (ADR-0477); null after a refusal, so a failure
  // never wears a tick.
  const [saved, setSaved] = useState<number | null>(null);
  const moving = useMotionOn();
  if (!on || !kept.data) return null;
  const owner = org.role === 'owner';
  const save = async (event: FormEvent) => {
    event.preventDefault();
    try { setStatus(COPY.retentionSaved((await client.setPlayLogRetention(Number(days ?? kept.data!.days))).days)); setSaved((count) => (count ?? 0) + 1); await kept.reload(); }
    catch (problem) { setStatus(errorText(problem)); setSaved(null); }
  };
  return <form className="biz-card" onSubmit={save}>
    <label className="biz-field">{COPY.retentionLabel}
      <input type="number" min={1} max={3650} disabled={!owner} value={days ?? String(kept.data.days)} onChange={(event) => setDays(event.target.value)} />
    </label>
    <p className="biz-quiet">{COPY.retentionNote(Math.round(kept.data.default_days / 365))}</p>
    {owner && <div className="biz-row"><button type="submit">{COPY.retentionSave}</button></div>}
    <p role="status" aria-live="polite">{moving && saved !== null && <DrawnTick key={saved} className="biz-saved-tick" />}{status}</p>
  </form>;
}

export function TermsCard({ initial, onAccepted }: { initial?: TermsAccess | null; onAccepted?: (terms: TermsAccess) => void } = {}) {
  const { org, client } = useBusiness();
  const on = businessOn(org.features, 'business.licensing');
  const access = useLoad(() => (on && !initial ? client.termsAccess() : Promise.resolve(initial ?? null)), [client, on, initial]);
  const [status, setStatus] = useState('');
  const terms = access.data ?? initial ?? null;
  if (!on || !terms) return null;
  const accept = async () => {
    try {
      const next = await client.acceptTerms();
      access.set(next);
      onAccepted?.(next);
      setStatus('');
    } catch (problem) {
      setStatus(errorText(problem));
    }
  };
  return <section className="biz-card" aria-labelledby="biz-terms">
    <h2 id="biz-terms">{COPY.termsTitle}</h2>
    {terms.accepted ? <p>{COPY.termsAccepted(terms.current_version)}</p> : <>
      <p role="alert">{COPY.termsNeeded(terms.current_version)}</p>
      <p><a href={terms.terms_path} target="_blank" rel="noopener noreferrer">{COPY.termsRead}</a></p>
      {terms.can_accept ? <button type="button" onClick={() => void accept()}>{COPY.termsAccept}</button> : <p>{COPY.termsAskOwner}</p>}
    </>}
    <p role="status" aria-live="polite">{status}</p>
  </section>;
}

export function ExtendGrace({ venue }: { venue: Venue }) {
  const { org, client } = useBusiness();
  const [reason, setReason] = useState('');
  const [status, setStatus] = useState('');
  if (!businessOn(org.features, 'business.licensing') || org.role !== 'owner') return null;
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    try { setStatus(COPY.extended(dayWords((await client.extendLicenceGrace(venue.id, reason)).extended_until))); }
    catch (problem) { setStatus(errorText(problem)); }
  };
  return <form className="biz-row" onSubmit={submit} aria-label={COPY.extendTitle(venue.name)}>
    <label className="biz-field">{COPY.extendReason}<input value={reason} required minLength={3} maxLength={500} onChange={(event) => setReason(event.target.value)} /></label>
    <button type="submit">{COPY.extendButton}</button>
    <span role="status" aria-live="polite">{status}</span>
  </form>;
}

/** Management waits while changed business terms are unaccepted (ADR-0449 BZ-0449-09); playback
 * and the staff control page never do. While the answer loads, or if it can't be read, the
 * page shows as normal: the server stays the judge of every change. */
export function TermsGate({ children, skip = false }: { children: ReactNode; skip?: boolean }) {
  const { org, client } = useBusiness();
  const on = !skip && businessOn(org.features, 'business.licensing');
  const access = useLoad(() => (on ? client.termsAccess() : Promise.resolve(null)), [client, on]);
  if (!on || !access.data || access.data.accepted) return <>{children}</>;
  return <section className="biz biz-stack"><h1>{COPY.termsTitle}</h1><TermsCard initial={access.data} onAccepted={access.set} /></section>;
}
