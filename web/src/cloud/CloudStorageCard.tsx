import { PageLink } from '../shell/PageLink';
import { Status } from '../ui/controls';
import { countOf } from '../ui/format';
import { Icon } from '../ui/Icon';
import { Meter } from '../ui/Meter';
import { bytes, displayCloudStorageUsed } from './api';
import type { CloudStorageFacts } from './cloudStorageFacts';
import './libraryWorkspace.css';

export const PLAN_PATH = '/account/billing';
export const CLOUD_SONGS_PATH = '/library?show=cloud';

/** What the card says under its meter about room, in one sentence. Exported for the tests. */
export function roomWords(facts: CloudStorageFacts): string {
  if (facts.over) return `You are ${bytes(facts.overBy)} over your plan’s Cloud storage. Uploading waits until there is room: remove songs you no longer need, or change your plan.`;
  if (facts.limit <= 0) return 'Your plan has no Cloud storage to add to. The songs already in your cloud library stay there and still play.';
  return `${bytes(Math.max(0, facts.limit - facts.used))} left on your plan.`;
}

/** Cloud storage on Workspace, Storage (library.places): how much of the plan's allowance the
 * cloud library uses, how many songs are in it, and the ways on (upload, see the songs, the
 * plan). It comes first on the tab for an account with Cloud storage, above this browser's own
 * storage, because that is where this account's music is kept. */
export function CloudStorageCard({ facts, songs }: { facts: CloudStorageFacts; songs: number | null }) {
  const capped = facts.limit > 0;
  const shownUsed = displayCloudStorageUsed(facts.used);
  return (
    <section className="ui-card lw-storage" aria-labelledby="cloud-storage-title">
      <div className="ui-card-head">
        <div>
          <h2 className="section-title" id="cloud-storage-title">Cloud storage</h2>
          <p className="section-lead">Songs you upload are kept in your cloud library and play on all your devices.</p>
        </div>
        <Status kind={facts.over ? 'warning' : 'ready'}>{facts.over ? 'Over your plan' : 'Kept in your cloud library'}</Status>
      </div>
      {capped
        ? <Meter kind="meter" label="Used of your plan" value={shownUsed} max={facts.limit} valueText={`${bytes(shownUsed)} of ${bytes(facts.limit)}`} warnAt={0.8} dangerAt={1} tone={facts.over ? 'danger' : undefined} />
        : <p><b>{bytes(shownUsed)}</b> stored.</p>}
      <p className="lw-storage-state" data-over={facts.over || undefined}>
        {songs !== null && <>{songs === 0 ? 'No songs in your cloud library yet. ' : `${countOf(songs, 'song')} in your cloud library. `}</>}
        {roomWords(facts)}
      </p>
      <div className="lw-actions-row">
        {facts.uploadPath && !facts.over && <PageLink to={facts.uploadPath} className={`button${songs === 0 ? ' primary' : ''}`}><Icon name="cloud" size="toolbar" />Upload music</PageLink>}
        {songs !== null && songs > 0 && <PageLink to={CLOUD_SONGS_PATH} className="button">See these songs</PageLink>}
        <PageLink to={PLAN_PATH} className="button">{facts.over ? 'Change your plan' : 'Plan & billing'}</PageLink>
      </div>
    </section>
  );
}
