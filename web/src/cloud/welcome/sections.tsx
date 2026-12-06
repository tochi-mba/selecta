import { useId, useState } from 'react';
import { Icon, IconName } from '../../ui/Icon';
import { V3_JOBS } from '../billingPlans';
import { addonsAt, extraPence, usePriceList } from '../livePrices';
import {
  formatPence, PARTY_PASS, PLAN_ORDER, perDayWords, PRICES_INCLUDE_VAT, STORAGE_ADDONS, TRIAL_LOCKER, yearlySavingPence,
  type PlanId, type PlanPrice, type PlanPrices, type StorageAddon, type StorageAddonId,
} from '../prices';
import './landing.css';

// The landing page's sections below the hero (cloud/Welcome.tsx), each behind its own flag
// (welcome/landingFlags.ts). Every sentence here is something the product does or keeps, checked
// against the code named beside it; nothing is a quote, a count of customers or a countdown.
// Styles: styles/boot.css (.welcome-promises, .welcome-yours, .welcome-plans), and for the
// dual-track plans welcome/landing.css.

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

// ---------- The dual-track plans (cloud.welcome_plans_dual) ----------

export type Period = 'month' | 'year';

/** What each v3 plan is for, in one line: Free's is the strip's own, Plus and Pro the plan cards'
 * job lines (cloud/billingPlans.ts V3_JOBS), so the two pages say the same thing. */
export const DUAL_PLAN_FOR: Record<PlanId, { icon: IconName; line: string }> = {
  free: PLAN_FOR.free,
  standard: { icon: 'mic', line: `${V3_JOBS.standard}.` },
  premium: { icon: 'users', line: `${V3_JOBS.premium}.` },
};

/** Yearly against twelve monthly payments for one plan, from its two real prices. */
export function yearlySaving(price: Pick<PlanPrice, 'monthPence' | 'yearPence'>): { pence: number; percent: number } {
  const pence = yearlySavingPence(price.monthPence, price.yearPence);
  const twelve = price.monthPence * 12;
  return { pence, percent: twelve > 0 ? (pence / twelve) * 100 : 0 };
}

/** The most yearly saves on any paid plan, in whole percent rounded down so it is never overstated;
 * 0 when yearly saves nothing anywhere. */
export function bestYearlyPercent(prices: PlanPrices): number {
  const best = Math.max(0, ...PLAN_ORDER.filter((id) => id !== 'free').map((id) => yearlySaving(prices[id]).percent));
  return Math.floor(best);
}

/** A price per day, averaged over the period it is paid for, in words. */
export function perDayOver(pence: number, period: Period): string | null {
  const day = Math.round(period === 'month' ? (pence * 12) / 365 : pence / 365);
  return day > 0 ? `about ${formatPence(day)} a day` : null;
}

/** A paid plan with a storage add-on, for the period shown: the two real prices added together.
 * `addons` are the add-ons at the amounts shown (Stripe's once read, livePrices.ts). */
export function withAddon(price: PlanPrice, addonId: StorageAddonId, period: Period, addons: readonly StorageAddon[] = STORAGE_ADDONS): { name: string; total: string } {
  const addon = addons.find((one) => one.id === addonId) ?? addons[0];
  const total = period === 'month' ? price.monthPence + addon.monthPence : price.yearPence + addon.yearPence;
  return { name: `${price.name} with ${addon.label}`, total: `${formatPence(total)} a ${period}` };
}

function PlanPriceLine({ price, period }: { price: PlanPrice; period: Period }) {
  if (price.id === 'free') return <p className="welcome-plan-price"><b>{formatPence(0)}</b></p>;
  const saving = yearlySaving(price);
  const day = perDayOver(period === 'month' ? price.monthPence : price.yearPence, period);
  return (
    <p className="welcome-plan-price">
      <b>{period === 'month' ? price.month : price.year}</b>
      {day && <small>{day}</small>}
      <span>{period === 'month' ? `or ${price.year}` : saving.pence > 0 ? `${formatPence(saving.pence)} less than paying monthly` : `or ${price.month}`}</span>
    </p>
  );
}

/** The optional second track: Cloud storage on top of Plus or Pro (cloud.welcome_storage_addons).
 * Choosing a size only shows what it comes to; nothing is bought here. */
function StorageTrack({ prices, addons, period }: { prices: PlanPrices; addons: readonly StorageAddon[]; period: Period }) {
  const name = useId();
  const [chosen, setChosen] = useState<StorageAddonId>(addons[0].id);
  const plus = withAddon(prices.standard, chosen, period, addons);
  const pro = withAddon(prices.premium, chosen, period, addons);
  return (
    <fieldset className="welcome-addon">
      <legend>Cloud storage, if you want it</legend>
      <p className="welcome-section-lead">Every plan plays the music on your own devices. Plus and Pro also have a {TRIAL_LOCKER.gb} GB trial locker in SelectaDJ’s cloud; for more room, add storage to either plan.</p>
      <div className="welcome-addon-sizes">
        {addons.map((one) => (
          <label key={one.id} data-chosen={one.id === chosen || undefined}>
            <input type="radio" name={name} value={one.id} checked={one.id === chosen} onChange={() => setChosen(one.id)} />
            <b>{one.label}</b>
            <span>{formatPence(period === 'month' ? one.monthPence : one.yearPence)} / {period}</span>
          </label>
        ))}
      </div>
      <p className="welcome-addon-total">{plus.name} comes to {plus.total}; {pro.name}, {pro.total}.</p>
    </fieldset>
  );
}

/** One night on Pro's terms for a host on Free or Plus (cloud.welcome_party_pass). */
function PassCallout({ pence }: { pence: number }) {
  const title = useId();
  return (
    <aside className="welcome-pass" aria-labelledby={title}>
      <span className="welcome-pass-mark" aria-hidden="true"><Icon name="users" /></span>
      <h3 id={title}>Party Night Pass, {formatPence(pence)} once</h3>
      <p>One room on Pro’s terms for a night, for a host on Free or Plus: up to {PARTY_PASS.guests} guests for up to {PARTY_PASS.roomHours} hours. Open it within {PARTY_PASS.hours} hours of buying; once open, it runs its full length.</p>
    </aside>
  );
}

/** Free, Plus and Pro with a Monthly and Yearly switch (cloud.welcome_plans_dual, which needs
 * billing.plans_v3). The prices are the one list the plan cards read, for catalogue v3
 * (cloud/prices.ts, cloud/livePrices.ts); the yearly saving is worked out from each plan's two real
 * prices and the switch names the best of them, rounded down. There is no "was" price and no
 * countdown; Monthly shows first.
 * The second track, Cloud storage, and the Party Night Pass each have a flag of their own. */
export function PlansDual({ storage, pass }: { storage: boolean; pass: boolean }) {
  const list = usePriceList(3);
  const { prices, includeVat } = list;
  const [period, setPeriod] = useState<Period>('month');
  const best = bestYearlyPercent(prices);
  return (
    <section className="welcome-plans" data-dual="" aria-labelledby="welcome-plans-title">
      <div className="welcome-plans-head">
        <h2 id="welcome-plans-title">Plans</h2>
        <div className="welcome-period" role="group" aria-label="Show prices by">
          <button type="button" aria-pressed={period === 'month'} onClick={() => setPeriod('month')}>Monthly</button>
          <button type="button" aria-pressed={period === 'year'} onClick={() => setPeriod('year')}>Yearly{best > 0 && <small>, save up to {best}%</small>}</button>
        </div>
      </div>
      <ul>
        {PLAN_ORDER.map((id) => (
          <li key={id} data-plan={id}>
            <h3><Icon name={DUAL_PLAN_FOR[id].icon} size="toolbar" />{prices[id].name}</h3>
            <PlanPriceLine price={prices[id]} period={period} />
            <p className="welcome-plan-for">{DUAL_PLAN_FOR[id].line}</p>
          </li>
        ))}
      </ul>
      <p className="welcome-plans-every">{EVERY_PLAN}{includeVat && <>{' '}<span data-testid="prices-include-vat">{PRICES_INCLUDE_VAT}</span></>}</p>
      {storage && <StorageTrack prices={prices} addons={addonsAt(list)} period={period} />}
      {pass && <PassCallout pence={extraPence(list, 'party_pass')} />}
    </section>
  );
}
