import { Icon, IconName } from '../../ui/Icon';
import { usePriceList } from '../livePrices';
import { formatPence, PLAN_ORDER, perDayWords, PRICES_INCLUDE_VAT, type PlanId } from '../prices';

// The landing page's sections below the hero (cloud/Welcome.tsx), each behind its own flag
// (welcome/landingFlags.ts). Every sentence here is something the product does or keeps, checked
// against the code named beside it; nothing is a quote, a count of customers or a countdown.
// Styles: styles/boot.css (.welcome-promises, .welcome-yours, .welcome-plans).

/** The three faults SelectaDJ's own rules rule out (cloud.welcome_promises, T-20261126-fd85).
 *
 * Reviews of other auto DJs name five: endings cut off, first verses skipped, clashing keys, the
 * same songs on repeat, and blending over vocals. Each was checked against the planner and the
 * browser engine, and the to-do item records the finding. Only what holds on every path a member's
 * mix can take is promised here, in words no stronger than the rule:
 * - no song twice: cloud/deviceMusicMixes.ts chooseSongs lists each song once, and the planner's
 *   beam only extends a mix with a song that is not in it (planner_core/beam.py plan_set);
 * - Never play: chooseSongs and the account planner (cloud_brain/planning_routes.py) leave a song
 *   marked Never play out of what they build; a start or ending the member chose still plays;
 * - pitch: tempos are matched by time-stretch (dsp/stretch.ts, which has no playback-rate path;
 *   render/dsp.py stretch_to_warp), never by changing the playback speed. The one deliberate pitch
 *   move is the key-moved blend (cloud.key_moved_blend, planner_core/recipes/key_move.py): only
 *   for two songs the member said fit once one is moved, and only for that transition, which is
 *   why the promise is about a pitch that slides with the tempo, not about any pitch change. It
 *   holds with that flag on or off, so the page reads no flag for it.
 * Endings, first verses, keys and vocals are not promised: the planner prefers good answers to all
 * four but allows exceptions, and the browser's own pick does not read keys or vocals. */
export const PROMISES: { fault: string; rule: string }[] = [
  { fault: 'Play the same song twice', rule: 'A mix SelectaDJ builds has each song in it once.' },
  { fault: 'Play a song you ruled out', rule: 'Mark a song Never play and SelectaDJ leaves it out of every mix it builds. You can still add it yourself.' },
  { fault: 'Let a song’s pitch slide with its tempo', rule: 'When two tempos need matching, SelectaDJ stretches time rather than changing the playback speed, so the pitch does not slide with the tempo. A song is only moved higher or lower when you said two songs fit once one is moved, and only for that transition.' },
];

export function Promises() {
  return (
    <section className="welcome-promises" aria-labelledby="welcome-promises-title">
      <h2 id="welcome-promises-title">Three things SelectaDJ will not do</h2>
      <p className="welcome-section-lead">Auto DJs get the same complaints again and again. These three are ruled out by how SelectaDJ is built.</p>
      <ul>
        {PROMISES.map((promise) => (
          <li key={promise.fault}>
            <span className="welcome-promise-mark" aria-hidden="true"><Icon name="close" size="compact" /></span>
            <h3>{promise.fault}</h3>
            <p>{promise.rule}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** "Your files. No platform can switch them off." (cloud.welcome_durability, T-20261126-3767).
 * SelectaDJ mixes files the member already has, so no streaming service can take the music away.
 * What it keeps is said in the words the privacy entry uses for music connected from a device
 * (copy.ts glossaryPrivacy): the song's details and measurements and a fingerprint, never the
 * audio. Saying only "title, artist and a fingerprint" understated it: album, genre, year,
 * length, codec and what was measured (tempo, key) are kept too. */
export const YOURS_TITLE = 'Your files. No platform can switch them off.';
// "never the audio" is said of music connected from a device only: an account with Cloud storage on
// uploads songs, and those are kept (copy.ts glossaryPrivacy says both halves once signed in)
export const YOURS_KEEPS = 'Your files stay where they are. For music you connect from a device, SelectaDJ keeps each song’s details and measurements, such as title, artist, length, tempo and key, and a fingerprint, never the audio.';

export function Durability() {
  return (
    <section className="welcome-yours" aria-labelledby="welcome-yours-title">
      <span className="welcome-yours-mark" aria-hidden="true"><Icon name="folder" /></span>
      <h2 id="welcome-yours-title">{YOURS_TITLE}</h2>
      <p>SelectaDJ mixes music files you already have, so no streaming service can remove a song from your set.</p>
      <p>{YOURS_KEEPS}</p>
    </section>
  );
}

/** What each plan is for, in one line (cloud.welcome_prices, T-20261126-012b). The paid lines are
 * the plan cards' own (Billing.tsx PLAN_JOBS); Free is the whole auto DJ, because no plan gates the
 * transitions (billing/plans.py lists only Rooms and Lucy's deep plan as Premium's own). */
export const PLAN_FOR: Record<PlanId, { icon: IconName; line: string }> = {
  free: { icon: 'music', line: 'The full auto DJ on your own music.' },
  standard: { icon: 'mic', line: 'Your own DJ, planning with you.' },
  premium: { icon: 'users', line: 'Host the night: guests request, you stay in charge.' },
};
export const EVERY_PLAN = 'Every plan, Free included, gets the transitions.';

/** Free, Standard and Premium, with the monthly price, the yearly total beside it and a small
 * per-day figure beside (never instead of) the monthly price. Prices are the one list the plan
 * cards read: the built-in ones (cloud/prices.ts) at once, and the ones Stripe has now when
 * `billing.live_prices` is on and they differ (cloud/livePrices.ts). There is no "was" price, no
 * countdown and nothing preselected.
 * "Prices include VAT" is said only when Stripe reports every price as tax inclusive. A price
 * made without a tax behaviour rests on the Stripe account's own tax settings, which the code
 * cannot read, so nothing is said about VAT for it (T-20261124-8c73). */
export function PlansStrip() {
  const { prices, includeVat } = usePriceList();
  return (
    <section className="welcome-plans" aria-labelledby="welcome-plans-title">
      <h2 id="welcome-plans-title">Plans</h2>
      <ul>
        {PLAN_ORDER.map((id) => {
          const price = prices[id];
          const day = perDayWords(price);
          return (
            <li key={id} data-plan={id}>
              <h3><Icon name={PLAN_FOR[id].icon} size="toolbar" />{price.name}</h3>
              {id === 'free'
                ? <p className="welcome-plan-price"><b>{formatPence(price.monthPence)}</b></p>
                : (
                  <p className="welcome-plan-price">
                    <b>{price.month}</b>
                    {day && <small>{day}</small>}
                    <span>or {price.year}</span>
                  </p>
                )}
              <p className="welcome-plan-for">{PLAN_FOR[id].line}</p>
            </li>
          );
        })}
      </ul>
      <p className="welcome-plans-every">{EVERY_PLAN}{includeVat && <>{' '}<span data-testid="prices-include-vat">{PRICES_INCLUDE_VAT}</span></>}</p>
    </section>
  );
}
