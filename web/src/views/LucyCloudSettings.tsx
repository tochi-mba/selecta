import { accountFlagOn, flagOn, type FlagId } from '../flags';
import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import type { DataClass, PhaseName, Phases } from '../lucy/types';
import { PHASES } from './LucySettings';
import '../styles/lucy.css';
import { Badge, Notice, SettingsCard } from '../cloud/AccountLayout';
import { Action, Skeleton } from '../ui/controls';
import { dateWords } from '../ui/format';
import { LUCY_TURNS_EVENT } from '../cloud/eventNames';
import { LUCY_USAGE_EVENT, windowsOf, type LucyMonth, type LucyWindows } from '../cloud/lucyUsage';
import { LucyMonthMeter, LucyUsageMeter } from './LucyUsageMeter';

/** Lucy's settings in Cloud mode (docs/saas/09-lucy-ai-gateway.md §9.5). Only the person's own
 * choices are here: Use Lucy and the phases Cloud has something behind, with the server's own list
 * of what SelectaDJ's AI provider is sent and what it is not. What Lucy remembers in Cloud is the house rules kept
 * on their own card (Settings, What Lucy remembers), which the server's list names as sent while that card is on;
 * Cloud sends no lyrics or listening history whatever was chosen (ADR-0476), so those rows are not offered. The
 * provider, model, address, key, limits and spending cap belong to the server in Cloud, so they
 * aren't shown at all; the plan's Lucy level and the share of Lucy left are shown instead, never a
 * count of turns (ADR-0484 rule 4). Local mode keeps using `LucySettings`, unchanged. */

/** Cloud's phases: the shared ones, and `auto_apply` (lucy.actions), which the server sends when
 * Lucy's actions are on: "Apply my mix changes without asking", off unless chosen. */
export type CloudPhases = Phases & { auto_apply?: boolean };

export type CloudLucy = {
  enabled: boolean;
  phases: CloudPhases;
  privacy: { share_lyrics: boolean; share_history: boolean };
  /** What SelectaDJ's AI provider is sent for this account and what it is not: the server works it
   * out from the data Lucy is really given (`lucy/cloud_cansee.py`), so this page keeps no copy. */
  data_classes?: DataClass[];
  tier: string;
  /** This month's allowance, for an account still measured by the month. Drawn only as a share. */
  usage: LucyMonth;
  /** ADR-0484: the one usage read model. Absent from a server that still measures by the month. */
  usage_windows?: (LucyWindows & { estimated_messages?: number | null }) | null;
  usage_cutover?: { at: number; time_zone: string };
};

type Request = <T>(path: string, init?: RequestInit) => Promise<T>;

/** A failure in words a person can use: a server's bare "Internal Server Error" (or no words at
 * all) said nothing, so it is said plainly; a reason the server gave on purpose is kept. */
export function plainProblem(error: unknown): string {
  const message = error instanceof Error ? error.message.trim() : '';
  if (!message || /^(internal server error|bad gateway|service unavailable|gateway timeout|not found)\.?$/i.test(message)) {
    return 'SelectaDJ couldn’t do that just now. Try again in a moment.';
  }
  return message;
}

/** Phases Cloud has nothing behind (ADR-0476): Lucy sees no listening history there, so the row that says she
 * remembers what you tell her and what you listen to is not offered. Her house rules have their own card. */
const NOT_IN_CLOUD: readonly PhaseName[] = ['memory'];

/** The two headings over the server's list (`data_classes`). What is on each list is never typed
 * here: it follows what Lucy is given for this account, so it changes when that does. */
export const SENT_TO_LUCYS_AI = 'When Lucy works on a request, SelectaDJ’s AI provider is sent:';
export const NOT_SENT_TO_LUCYS_AI = 'Never sent:';

/** Said on `window` when the server says a Lucy turn was settled (CloudApp's event stream). */
export { LUCY_TURNS_EVENT };

export function LucyCloudSettings({ request, features = {} }: { request: Request; features?: Record<string, boolean> }) {
  const [status, setStatus] = useState<CloudLucy | null>(null);
  const [enabled, setEnabled] = useState(true);
  const [phases, setPhases] = useState<CloudPhases | null>(null);
  const [privacy, setPrivacy] = useState({ share_lyrics: false, share_history: false });
  const [problem, setProblem] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState('');

  // Read once per mount: a parent that hands over a new `request` on each render mustn't throw
  // away what the person has ticked but not saved yet.
  const asked = useRef(request);
  asked.current = request;
  const live = useRef(true);
  const load = useCallback(async (retried = false) => {
    setProblem('');
    try {
      const next = await asked.current<CloudLucy>('/account/lucy');
      if (!live.current) return;
      setStatus(next); setEnabled(next.enabled); setPhases(next.phases); setPrivacy(next.privacy);
      // Try again goes away once the settings are here, and the keyboard's focus went with it to
      // the top of the page: it lands on the card's title instead
      if (retried) window.requestAnimationFrame(() => {
        const title = document.getElementById('lucy-cloud-title');
        if (!title || document.activeElement !== document.body) return;
        title.tabIndex = -1;
        title.focus();
      });
    } catch (error) {
      if (live.current) setProblem(plainProblem(error));
      return false; // said here, so Try again draws no tick
    }
  }, []);
  useEffect(() => {
    live.current = true;
    void load();
    return () => { live.current = false; };
  }, [load]);
  // ADR-0476 item 31: a turn settled on any device; only the meter is read again, so choices
  // ticked here but not saved yet stay as they are
  useEffect(() => {
    const again = () => {
      void asked.current<CloudLucy>('/account/lucy')
        .then((next) => { if (live.current) setStatus((was) => (was ? { ...was, usage: next.usage, usage_windows: next.usage_windows, usage_cutover: next.usage_cutover } : was)); })
        .catch(() => { /* usage stays as last read, and the next read tries again */ });
    };
    window.addEventListener(LUCY_TURNS_EVENT, again);
    window.addEventListener(LUCY_USAGE_EVENT, again);
    return () => {
      window.removeEventListener(LUCY_TURNS_EVENT, again);
      window.removeEventListener(LUCY_USAGE_EVENT, again);
    };
  }, []);

  if (!status || !phases) {
    return (
      <SettingsCard id="lucy-cloud" className="lucy-settings" title="Lucy" about="Whether to use Lucy, and what it may do." busy={!problem}>
        {problem
          // a way on from here: without it the only way to try again was to reload the page
          ? <Notice tone="danger" role="alert" action={<Action run={() => load(true)} working="Trying again…">Try again</Action>}><strong>Lucy’s settings could not be loaded.</strong> <span>{problem}</span></Notice>
          : <Skeleton variant="rows" lines={3} label="Loading Lucy’s settings" />}
      </SettingsCard>
    );
  }

  // the new meter only when the server sends its figures, never from a flag alone (ADR-0484)
  const windows = windowsOf(status.usage_windows);
  const estimate = status.usage_windows?.estimated_messages;
  const showEstimate = windows && typeof estimate === 'number' && Number.isSafeInteger(estimate) && estimate >= 0;
  const shown = PHASES.filter((phase) => !NOT_IN_CLOUD.includes(phase.name) && ([] as FlagId[]).concat(phase.flag ?? []).every((flag) => accountFlagOn(flag, features)));
  // lucy.actions: the account's own features first, then the one read of the shell's flags
  const actionsOn = accountFlagOn('lucy.actions', features) && flagOn('lucy.actions');
  const sent = (status.data_classes ?? []).filter((item) => item.sent);
  const kept = (status.data_classes ?? []).filter((item) => !item.sent);
  const changed = enabled !== status.enabled || JSON.stringify(phases) !== JSON.stringify(status.phases)
    || privacy.share_lyrics !== status.privacy.share_lyrics || privacy.share_history !== status.privacy.share_history;
  const save = async (event: FormEvent) => {
    event.preventDefault();
    // the button stays focusable while it can't be pressed (below), so the press is refused here
    if (saving || !changed) return;
    setSaving(true); setProblem(''); setSaved('');
    try {
      const next = await request<CloudLucy>('/account/lucy', { method: 'PUT', body: JSON.stringify({ enabled, phases, privacy }) });
      setStatus(next); setEnabled(next.enabled); setPhases(next.phases); setPrivacy(next.privacy);
      // said once, in the line beside the button (a toast as well was the same news twice)
      setSaved('Saved.');
    } catch (error) { setProblem(plainProblem(error)); }
    finally { setSaving(false); }
  };

  return (
    <SettingsCard
      id="lucy-cloud"
      className="lucy-settings"
      title="Lucy on your plan"
      badge={<Badge>{status.tier}</Badge>}
      about="Your plan sets how much Lucy can do. You choose whether to use it and what it may do."
    >
      {/* ADR-0487 rule 11: said before the switch, to Free and paid alike, in the account’s own
          time zone (the switch is a month start there). The words wait on the owner’s approval
          (LM-0487-05) with the email’s. */}
      {status.usage_cutover && !windows && (
        <Notice role="note">
          <strong>Lucy’s allowance changes on {dateWords(status.usage_cutover.at, { timeZone: status.usage_cutover.time_zone })}.</strong>{' '}
          <span>In place of one share for the month, you’ll have a share for each five-hour session and a share for each week. The price of your plan stays the same.</span>
        </Notice>
      )}
      {windows ? <LucyUsageMeter windows={windows} /> : <LucyMonthMeter month={status.usage} />}
      {showEstimate && (
        <p className="hint">About {estimate} more {estimate === 1 ? 'message' : 'messages'} like your recent ones.</p>
      )}
      <form onSubmit={(event) => void save(event)}>
        <fieldset>
          <legend>Use</legend>
          <label className="choice"><input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} /> Use Lucy</label>
          <p className="hint">Turning Lucy off never changes your mixes or your music.</p>
          {shown.map((phase) => (
            <label key={phase.name} className="choice lucy-setting-line">
              <input type="checkbox" checked={phases[phase.name as PhaseName]} disabled={!enabled} onChange={(event) => setPhases({ ...phases, [phase.name]: event.target.checked })} />
              <span><b>{phase.label}</b> <span className="soft">{phase.about}</span></span>
            </label>
          ))}
          {actionsOn && (
            <>
              <label className="choice lucy-setting-line">
                <input type="checkbox" checked={phases.auto_apply === true} disabled={!enabled} aria-describedby="lucy-cloud-auto-apply" onChange={(event) => setPhases({ ...phases, auto_apply: event.target.checked })} />
                <span><b>Apply my mix changes without asking</b> <span className="soft">Lucy’s changes to your mix apply as soon as she makes them, with Undo on her card.</span></span>
              </label>
              <p className="hint" id="lucy-cloud-auto-apply">Playback, rooms and song marks always ask you first.</p>
            </>
          )}
        </fieldset>
        {/* the two sharing choices change nothing in Cloud (ADR-0476), so they are not offered;
            what was saved for them is kept and sent back as it was */}
        {(sent.length > 0 || kept.length > 0) && (
          <fieldset>
            <legend>Privacy</legend>
            {sent.length > 0 && (
              <>
                <p className="hint" id="lucy-cloud-sent">{SENT_TO_LUCYS_AI}</p>
                <ul className="hint" aria-labelledby="lucy-cloud-sent">{sent.map((item) => <li key={item.id}>{item.label}</li>)}</ul>
              </>
            )}
            {kept.length > 0 && (
              <>
                <p className="hint" id="lucy-cloud-not-sent">{NOT_SENT_TO_LUCYS_AI}</p>
                <ul className="hint" aria-labelledby="lucy-cloud-not-sent">{kept.map((item) => <li key={item.id}>{item.label}</li>)}</ul>
              </>
            )}
          </fieldset>
        )}
        {problem && <Notice tone="danger" role="alert"><strong>Your changes were not saved.</strong> <span>{problem}</span></Notice>}
        <div className="row wrap lucy-cloud-save">
          {/* aria-disabled, never disabled: a disabled button drops the keyboard's focus to the top
              of the page the moment a save starts or ends */}
          <button type="submit" className={changed ? 'primary' : undefined} aria-disabled={saving || !changed || undefined} aria-busy={saving || undefined}>{saving ? 'Saving…' : 'Save changes'}</button>
          <span className="hint" role="status">{saving ? '' : changed ? 'You have changes that are not saved yet.' : saved ? 'All changes saved.' : ''}</span>
        </div>
      </form>
    </SettingsCard>
  );
}
