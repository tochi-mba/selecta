import { useId } from 'react';
import type { Consent } from './checkout';

/** The three UK consents before a payment for digital content: the terms, starting at once, and
 * the 14-day right that starting at once can end. One form for a plan and for a Party Night Pass,
 * so the wording a buyer agrees to is the same wherever they pay. */
export function ConsentForm({ consent, onChange, version, legend = 'Before subscribing', about }: {
  consent: Consent;
  onChange: (next: Consent) => void;
  version: string;
  legend?: string;
  /** what the 14-day right covers here, when it is not a subscription */
  about?: string;
}) {
  const id = useId();
  const tick = (key: keyof Consent) => (event: React.ChangeEvent<HTMLInputElement>) => onChange({ ...consent, [key]: event.target.checked });
  return (
    <fieldset className="cloud-legal" aria-describedby={`${id}-about`}>
      <legend><h3>{legend}</h3></legend>
      <p id={`${id}-about`}>{about ?? 'UK law gives you 14 days to cancel a digital subscription. If you ask us to start now, you can use SelectaDJ Cloud straight away, and you may lose that right once the service has been fully provided. Tick each box to agree.'}</p>
      <label><input type="checkbox" checked={consent.terms} onChange={tick('terms')} /> {legend === 'Before subscribing' ? 'I agree to the subscription terms.' : 'I agree to the terms.'}</label>
      <label><input type="checkbox" checked={consent.immediate} onChange={tick('immediate')} /> I ask for access to start immediately.</label>
      <label><input type="checkbox" checked={consent.cancellation} onChange={tick('cancellation')} /> I understand my 14-day cancellation right and when I may lose it.</label>
      {version
        ? <p className="cloud-consent-version">Consent wording version {version}</p>
        : <p className="cloud-inline-error">Checkout isn’t set up for this site.</p>}
    </fieldset>
  );
}
