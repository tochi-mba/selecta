import { backWords, expiresSoon, expiryWords, extraWords, leftWords, lineWords, monthBackDay, monthShare, stateWords, usageLines, useLucyUsageNews, whenWords, type LucyExtra, type LucyMonth, type LucyUsageLine, type LucyWindows } from '../cloud/lucyUsage';
import { Icon } from '../ui/Icon';
import { Meter, type MeterTone } from '../ui/Meter';
import '../styles/lucy.css';

/** The full Lucy usage meter (ADR-0484 rules 3 and 4): "This session" and "This week", each a bar
 * of what is left with when it comes back, in words, and "Extra usage" while a pack has a balance. Free, Standard and Premium see the same
 * layout. Only the share left is ever shown, never what is counted behind it. */

/** Here a full bar is good news, the other way round from storage, so the tone is said outright. */
const TONE: Record<LucyUsageLine['window']['state'], MeterTone> = { ok: 'neutral', near: 'warning', spent: 'danger' };

function UsageLine({ line }: { line: LucyUsageLine }) {
  const { window: share, kind, name } = line;
  const state = stateWords(share.state);
  const back = backWords(share, kind);
  return (
    <div className="lucy-usage-line" data-state={share.state}>
      <p className="lucy-usage-words">
        <b>{name}</b>
        <span className="lucy-usage-figure">{leftWords(share)}{back ? <span className="soft"> · {back}</span> : null}</span>
      </p>
      <Meter kind="meter" label={name} showLabel={false} value={share.left} max={100} valueText={lineWords(share, kind)} tone={TONE[share.state]} />
      {/* warning and failed are one colour in the design system: the mark and the words tell them apart */}
      {share.state === 'near' && <p className="lucy-usage-state"><Icon name="warning" size="compact" /> {state}</p>}
      {share.state === 'spent' && <p className="lucy-usage-state"><Icon name="minus" size="compact" /> {state}</p>}
    </div>
  );
}

/** The third line (ADR-0486 rule 7): prepaid extra usage, as a share of the last pack bought, with
 * when it runs out. Drawn only while the server sends a balance. */
function ExtraLine({ extra }: { extra: LucyExtra }) {
  const expiry = expiryWords(extra);
  const soon = expiresSoon(extra);
  return (
    <div className="lucy-usage-line lucy-usage-extra" data-state={soon ? 'near' : 'ok'}>
      <p className="lucy-usage-words">
        <b>Extra usage</b>
        <span className="lucy-usage-figure">{`${extra.left}% left`}{expiry ? <span className="soft"> · {expiry}</span> : null}</span>
      </p>
      <Meter kind="meter" label="Extra usage" showLabel={false} value={extra.left} max={100} valueText={extraWords(extra)} tone="neutral" />
      {soon && <p className="lucy-usage-state"><Icon name="warning" size="compact" /> Expires soon</p>}
    </div>
  );
}

export function LucyUsageMeter({ windows, className = '' }: { windows: LucyWindows; className?: string }) {
  useLucyUsageNews(windows);
  const until = windows.session ? whenWords(windows.session.back_words) : '';
  return (
    <div className={`lucy-usage ${className}`.trim()}>
      {usageLines(windows).map((line) => <UsageLine key={line.kind} line={line} />)}
      {windows.lighter && (
        <p className="lucy-usage-note" role="note">
          A lighter Lucy is answering until this session ends{until ? ` ${until}` : ''}. After that Lucy is back to normal.
        </p>
      )}
      {windows.extra && <ExtraLine extra={windows.extra} />}
    </div>
  );
}

/** Lucy's usage for an account the server still measures by the month (`lucy.usage_windows` off):
 * one line, "This month", with the share left and the day it comes back, drawn like the session and
 * week lines. Only the share is shown, never the count behind it, because Lucy is never described in
 * turns (ADR-0484 rule 4). */
export function LucyMonthMeter({ month, timeZone, className = '' }: { month: LucyMonth; timeZone?: string; className?: string }) {
  const share = monthShare(month);
  if (!share) {
    return (
      <div className={`lucy-usage ${className}`.trim()}>
        <p className="lucy-usage-note">Lucy on your plan is fair use, with a very high limit.</p>
      </div>
    );
  }
  const day = monthBackDay(month.resets_at, timeZone);
  const back = day ? `back ${day}` : '';
  const state = stateWords(share.state);
  return (
    <div className={`lucy-usage ${className}`.trim()}>
      <div className="lucy-usage-line" data-state={share.state}>
        <p className="lucy-usage-words">
          <b>This month</b>
          <span className="lucy-usage-figure">{`${share.left}% left`}{back ? <span className="soft"> · {back}</span> : null}</span>
        </p>
        <Meter kind="meter" label="This month" showLabel={false} value={share.left} max={100} valueText={[`${share.left}% left`, back].filter(Boolean).join(', ')} tone={TONE[share.state]} />
        {share.state === 'near' && <p className="lucy-usage-state"><Icon name="warning" size="compact" /> {state}</p>}
        {share.state === 'spent' && <p className="lucy-usage-state"><Icon name="minus" size="compact" /> {state}</p>}
      </div>
      {/* a bar that is empty is not words: say what it means, and when it ends */}
      {share.state === 'spent' && (
        <p className="lucy-usage-note" role="note">
          {month.fair_use
            ? 'You’ve used this month’s share of Lucy. Quick questions still work.'
            : 'You’ve used this month’s share of Lucy, so Lucy can’t take a new request yet.'}
          {day ? ` It comes back on ${day}.` : ''}
        </p>
      )}
      {month.fair_use && <p className="hint">Quick questions on your plan don’t use this share: they are fair use, with a very high limit.</p>}
    </div>
  );
}
