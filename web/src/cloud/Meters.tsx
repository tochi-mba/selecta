import { accountFlagOn } from '../flags';
import { Meter as Bar } from '../ui/Meter';
import { NumberRoll } from '../feel/numberRoll';
import { Account, Allowance, bytes, displayCloudStorageUsed, holdsHostedStorage, isOverQuota, resetWords } from './api';
import { windowsOf, type LucyMonth, type LucyWindows } from './lucyUsage';
import { LucyMonthMeter, LucyUsageMeter } from '../views/LucyUsageMeter';

// The usage meters on Plan & billing (docs/saas/11-ui-ux.md §11.1): storage used of the limit,
// songs analysed today, the share of Lucy left and exports this month, each with when it resets.
// Lucy is only ever a share, never a count of turns (ADR-0484 rule 4).
// The numbers are the server's, from the rows it enforces with; the page only draws them.

function percentOf(used: number, limit: number | null) {
  if (!limit) return 0;
  return Math.min(100, (used / limit) * 100);
}

/** One meter: what is counted on the left, the figure on the right (the amount used stands out,
 * the allowance follows it), the bar under both, then when it starts again in one quiet line. */
function Meter({ label, used, limit, figure, rest, note, reset, warn }: { label: string; used: number; limit: number | null; figure: string; rest: string; note?: string; reset?: string; warn?: boolean }) {
  const percent = percentOf(used, limit);
  const words = `${figure} ${rest}`;
  const under = [note, reset].filter(Boolean).join(' · ');
  return (
    <section className={`cloud-card cloud-meter-card${warn ? ' warn' : ''}`} aria-label={label} data-glow="">
      <p className="cloud-meter-name">{label}</p>
      {/* the figure rolls to a new value; what is read out and copied is always the same words */}
      <h3><span className="cloud-meter-figure"><NumberRoll value={used} format={() => figure} /></span> {rest}</h3>
      {limit !== null
        ? <Bar kind="meter" label={label} showLabel={false} value={Math.round(percent)} max={100} valueText={words} warnAt={0.8} dangerAt={1} tone={warn ? 'danger' : undefined} />
        : <p className="cloud-meter-free">Fair use: no fixed limit on your plan.</p>}
      {under && <p className="cloud-meter-reset">{under}</p>}
    </section>
  );
}

/** Lucy's usage on Plan & billing (ADR-0484): the same lines as Lucy's settings. The session and week
 * whenever the server sends the new figures, and otherwise the share of this month left; never a
 * count of turns. */
function LucyUsageCard({ windows, month, timeZone }: { windows: LucyWindows | null; month: LucyMonth; timeZone?: string }) {
  return (
    <section className="cloud-card cloud-meter-card lucy-usage-card" aria-label="Lucy usage" data-glow="">
      <p className="cloud-meter-name">Lucy</p>
      {windows ? <LucyUsageMeter windows={windows} /> : <LucyMonthMeter month={month} timeZone={timeZone} />}
    </section>
  );
}

/** A count in the reader's own grouping, so 5000 reads as 5,000. */
const count = (value: number) => value.toLocaleString();

/** "12" and "of 5,000 songs", or "12" and "songs" where nothing caps it. */
function allowanceParts(allowance: Pick<Allowance, 'used' | 'limit'>, unit: string) {
  return { figure: count(allowance.used), rest: allowance.limit === null ? unit : `of ${count(allowance.limit)} ${unit}` };
}

/** Where the meters payload says whether this account has hosted storage at all (ADR-0464,
 * BF-0456-06): "none" means nothing is stored and nothing can be, so there is no quota to warn
 * about; "hosted", or a server that doesn't say, keeps the storage meter exactly as it was. */
export type StorageMode = 'hosted' | 'none';

export function storageMode(account: Pick<Account, 'usage'>): StorageMode {
  const mode = (account.usage as (Account['usage'] & { storage_mode?: string }) | undefined)?.storage_mode;
  return mode === 'none' ? 'none' : 'hosted';
}

export function StorageMeter({ account }: { account: Account }) {
  // Music that stays on the member's own devices is not stored here, so there is nothing to
  // meter: the storage line shows only for an account that holds hosted storage (BF-0464-02).
  if (!holdsHostedStorage(account)) return null;
  const storage = account.usage?.storage;
  const used = storage?.used_bytes ?? account.entitlement.storage_used_bytes;
  const shownUsed = displayCloudStorageUsed(used);
  const limit = storage?.limit_bytes ?? account.entitlement.storage_limit_bytes;
  const over = isOverQuota(account);
  // "Cloud storage" is the allowance's one name (docs/glossary.md): the space uploaded songs take
  return <Meter label="Cloud storage" used={shownUsed} limit={limit} warn={over} figure={bytes(shownUsed)} rest={`of ${bytes(limit)}`}
    reset={over ? `${bytes(storage?.over_by_bytes ?? Math.max(0, used - limit))} over your plan` : `${bytes(Math.max(0, limit - used))} free`} />;
}

/** Whether this account has anything to meter at all; with nothing, the Usage card is left out. */
export function hasMeters(account: Account) {
  if (holdsHostedStorage(account)) return true;
  return Boolean(account.usage) && accountFlagOn('lucy', account.features);
}

export function Meters({ account }: { account: Account }) {
  const usage = account.usage;
  const zone = account.user.timezone;
  if (!usage) return <div className="cloud-meters acct-usage"><StorageMeter account={account} /></div>;
  const lucy = usage.lucy_turns_month;
  const exports = usage.exports_month;
  const lucyWindows = windowsOf(usage.lucy_windows);
  // Analysis and export allowances count server work on hosted audio. A browser-first account
  // analyses and exports on its own device, so showing them would meter something never used.
  const hosted = holdsHostedStorage(account);
  return (
    <div className="cloud-meters acct-usage">
      <StorageMeter account={account} />
      {hosted && <Meter label="Songs analysed today" used={usage.analysis_today.used} limit={usage.analysis_today.limit}
        {...allowanceParts(usage.analysis_today, 'songs')} reset={resetWords(usage.analysis_today.resets_at, 'day', zone)} />}
      {accountFlagOn('lucy', account.features) && <LucyUsageCard windows={lucyWindows} month={lucy} timeZone={zone} />}
      {hosted && accountFlagOn('export', account.features) && <Meter label="Exports this month" used={exports.used} limit={exports.limit} warn={exports.blocked}
        {...allowanceParts(exports, 'exports')}
        reset={exports.blocked ? 'Paused while you are over your Cloud storage limit' : `${resetWords(exports.resets_at, 'month', zone)} · kept ${exports.retention_days} days`} />}
    </div>
  );
}
