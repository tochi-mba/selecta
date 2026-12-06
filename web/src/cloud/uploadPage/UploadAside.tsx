import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { flagListed } from '../../flags';
import { LinkIfThere } from '../../shell/PageLink';
import { ConfirmDialog } from '../../ui/ConfirmDialog';
import { Truncate } from '../../ui/format';
import { Icon } from '../../ui/Icon';
import { Meter } from '../../ui/Meter';
import { bytes, holdsHostedStorage, isOverQuota, type Account, type Api } from '../api';
import { uploadRows, uploadSnapshot } from '../cloudUploadQueue';
import { BROWSER_MIX_NEEDS } from '../deviceMusicMixes';
import { totalsOf, type SongsStatus } from '../hosted/hostedWords';
import { unfinishedUploads, type UploadSession } from '../uploadParts';
import type { Pickers } from './UploadPicker';
import { songs } from './uploadPageWords';
import { sessionsInUse } from './uploadRun';

// What sits beside the list on Upload music (`cloud.upload_page`): Cloud storage used and left,
// the uploads that did not finish, what happens to a song once it is uploaded, and, when songs
// have just been added, where they went.

export type Storage = { used: number; limit: number; left: number; over: boolean; overBy: number };

/** Cloud storage as the account's usage gives it, or null for an account that keeps none. */
export function storageOf(account: Account | undefined): Storage | null {
  if (!account || !holdsHostedStorage(account)) return null;
  const storage = account.usage?.storage;
  const used = storage?.used_bytes ?? account.entitlement.storage_used_bytes;
  const limit = storage?.limit_bytes ?? account.entitlement.storage_limit_bytes;
  return { used, limit, left: Math.max(0, limit - used), over: isOverQuota(account), overBy: storage?.over_by_bytes ?? Math.max(0, used - limit) };
}

/** Cloud storage, quietly: how much is left, the bar, and the way to more once it runs low. With
 * `cloud.upload_pipeline` and songs listed, also what this upload adds and what it still has to
 * send, so the space a big upload takes is never a surprise. */
export function UploadStorage({ storage, run }: { storage: Storage; run?: { added: number; toCome: number } }) {
  const titleId = useId();
  const share = storage.limit > 0 ? storage.used / storage.limit : 0;
  const low = storage.over || share >= 0.8;
  return (
    <section className="up-card up-storage" aria-labelledby={titleId}>
      <div className="up-storage-head">
        <h2 className="up-title" id={titleId}>Cloud storage</h2>
        <p className="up-storage-left">{storage.over ? `${bytes(storage.overBy)} over your plan` : `${bytes(storage.left)} left`}</p>
      </div>
      <Meter kind="meter" label="Cloud storage used" showLabel={false} value={Math.min(storage.used, storage.limit)} max={Math.max(storage.limit, 1)}
        valueText={`${bytes(storage.used)} of ${bytes(storage.limit)} used`} warnAt={0.8} dangerAt={1} tone={storage.over ? 'danger' : undefined} />
      <p className="up-storage-used">{`${bytes(storage.used)} of ${bytes(storage.limit)} used`}</p>
      {run && run.added + run.toCome > 0 && (
        <p className="up-storage-run">{[
          run.added > 0 ? `This upload has added ${bytes(run.added)}.` : '',
          run.toCome > 0 ? `${bytes(run.toCome)} still to send${run.toCome > storage.left ? `, more than the ${bytes(storage.left)} left` : ''}.` : '',
        ].filter(Boolean).join(' ')}</p>
      )}
      {low && <p className="up-storage-more"><LinkIfThere to="/account/billing">See plans with more storage</LinkIfThere></p>}
    </section>
  );
}

/** What happens to a song, said before anything is uploaded. */
export function UploadFacts() {
  const titleId = useId();
  return (
    <section className="up-card up-facts" aria-labelledby={titleId}>
      <h2 className="up-title" id={titleId}>What happens to your songs</h2>
      <ul>
        <li>They are kept in your cloud library, private to your account.</li>
        <li>SelectaDJ checks each file is real audio before it is added.</li>
        <li>Each song is then analysed so it can be mixed. That takes a little while, and your songs appear in your Library as each one is ready.</li>
      </ul>
    </section>
  );
}

// --- uploads that did not finish ------------------------------------------------------------------

/** How many uploads are let go at once when clearing. */
const CLEAR_AT_ONCE = 4;
/** `storage.clear_uploads_together`: how many one request lets go (the server's most), and how
 * many such requests are out at once. */
const CLEAR_TOGETHER = 50;
const CLEAR_REQUESTS_AT_ONCE = 2;

/** Take the next `size` off the end of `left`, or nothing once it is empty. */
function nextBatch<T>(left: T[], size: number): T[] {
  return left.splice(Math.max(0, left.length - size), size);
}

export type Leftovers = {
  sessions: UploadSession[];
  /** Every upload the server holds open, this list's own included: a chosen song that matches
   * one only carries on, and its Cloud storage is already set aside (T-20261129-fd56). */
  all: UploadSession[];
  /** While clearing: how many are gone of how many. */
  clearing: { done: number; total: number } | null;
  clear: () => Promise<void>;
};

/** The uploads the server still holds open that nothing in this tab is sending: the page's own
 * run and the upload queue for songs on this device (cloudUploadQueue.ts) are left out. `kept`
 * (`cloud.upload_resume`): the list that came back after a reload; when it arrives, the ones its
 * songs were going into are left out too, whichever answered first. */
export function useLeftovers(api: Api, workspaceId: string, scope: string, running: boolean, kept?: unknown): Leftovers {
  const [sessions, setSessions] = useState<UploadSession[]>([]);
  const [all, setAll] = useState<UploadSession[]>([]);
  const [clearing, setClearing] = useState<Leftovers['clearing']>(null);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const notMine = useCallback((found: UploadSession[]) => {
    const mine = sessionsInUse(scope);
    const queued = uploadSnapshot().workspaceId === workspaceId ? new Set(uploadRows().map((row) => row.sessionId)) : new Set<string | null>();
    return found.filter((session) => !mine.has(session.id) && !queued.has(session.id));
  }, [workspaceId, scope]);
  const load = useCallback(async () => {
    try {
      const found = await unfinishedUploads(api, workspaceId);
      if (live.current) {
        setAll(found);
        setSessions(notMine(found));
      }
    } catch {
      // the line is a convenience: choosing the same files again still carries them on
    }
  }, [api, workspaceId, notMine]);
  // on opening, and again whenever a run ends (it may have finished some, or left some)
  useEffect(() => { if (!running) void load(); }, [load, running]);
  useEffect(() => { if (kept) setSessions(notMine(all)); }, [kept, all, notMine]);
  const clear = useCallback(async () => {
    const all = [...sessions];
    const total = all.length;
    let done = 0;
    setClearing({ done, total });
    const counted = (count: number) => {
      done += count;
      if (live.current) setClearing({ done, total });
    };
    // one each: a closed tab leaves the rest listed
    const oneByOne = async (left: UploadSession[]) => {
      await Promise.all(Array.from({ length: Math.min(CLEAR_AT_ONCE, left.length) }, async () => {
        for (;;) {
          const session = left.pop();
          if (!session) return;
          // a failed one stays open and is listed again by the reload below
          await api(`/uploads/${encodeURIComponent(session.id)}`, { method: 'DELETE' }, workspaceId).catch(() => undefined);
          counted(1);
        }
      }));
    };
    if (flagListed('storage.clear_uploads_together')) {
      // many to a request; a request that fails (an older server, a lost connection) clears its
      // uploads one each instead, so the outcome is the same either way
      await Promise.all(Array.from({ length: Math.min(CLEAR_REQUESTS_AT_ONCE, Math.ceil(total / CLEAR_TOGETHER)) }, async () => {
        for (;;) {
          const batch = nextBatch(all, CLEAR_TOGETHER);
          if (!batch.length) return;
          const body = JSON.stringify({ ids: batch.map((session) => session.id) });
          const sent = await api('/uploads/clear', { method: 'POST', body }, workspaceId).then(() => true, () => false);
          if (sent) counted(batch.length);
          else await oneByOne(batch);
        }
      }));
    } else {
      await oneByOne(all);
    }
    await load();
    if (live.current) setClearing(null);
  }, [api, workspaceId, sessions, load]);
  return { sessions, all, clearing, clear };
}

/** Names listed behind the disclosure, then "and N more". */
const NAMES_SHOWN = 100;

/** One calm line for every upload that did not finish, with one way to carry on and one to clear. */
export function UploadLeftovers({ leftovers, pickers, disabled }: { leftovers: Leftovers; pickers: Pickers; disabled: boolean }) {
  const titleId = useId();
  const [asking, setAsking] = useState(false);
  const { sessions, clearing } = leftovers;
  const count = sessions.length;
  if (!count && !clearing) return null;
  const one = count === 1;
  return (
    <section className="up-card up-leftovers" aria-labelledby={titleId}>
      <h2 className="up-title" id={titleId}>{clearing ? `Clearing ${clearing.done} of ${clearing.total}` : one ? '1 upload did not finish' : `${count.toLocaleString()} uploads did not finish`}</h2>
      {!clearing && (
        <>
          <p className="up-lead">{one
            ? 'Choose the same file again and it carries on from where it stopped.'
            : `Choose the same files${pickers.folders ? ' or folder' : ''} again and each one carries on from where it stopped.`}</p>
          <div className="up-leftovers-actions">
            <button type="button" disabled={disabled} onClick={pickers.openFiles}>Choose files</button>
            {pickers.folders && <button type="button" disabled={disabled} onClick={pickers.openFolder}>Choose a folder</button>}
            <button type="button" className="quiet" onClick={() => setAsking(true)}>{one ? 'Clear it' : 'Clear them'}</button>
          </div>
          <details className="up-leftovers-names">
            <summary>{one ? 'Show its name' : 'Show their names'}</summary>
            <ul>
              {sessions.slice(0, NAMES_SHOWN).map((session) => <li key={session.id}><Truncate text={session.name} /></li>)}
            </ul>
            {count > NAMES_SHOWN && <p>{`And ${(count - NAMES_SHOWN).toLocaleString()} more.`}</p>}
          </details>
        </>
      )}
      {asking && (
        <ConfirmDialog
          title={one ? 'Clear this unfinished upload?' : `Clear ${count.toLocaleString()} unfinished uploads?`}
          body={`What was sent so far is removed, so ${one ? 'it starts' : 'they start'} from the beginning next time. The files on your device are not touched.`}
          confirmLabel={one ? 'Clear it' : 'Clear them'}
          cancelLabel={one ? 'Keep it' : 'Keep them'}
          onConfirm={() => { void leftovers.clear(); }}
          onClose={() => setAsking(false)}
        />
      )}
    </section>
  );
}

// --- after songs were added -----------------------------------------------------------------------

const FOLLOW_MS = 5000;

/** How many songs the cloud studio still has to analyse, and how many songs the library holds:
 * asked once songs have been added, then followed while any are waiting and the page is in view.
 * Null where the account has no cloud studio to ask, or the answer cannot be read. */
function useAnalysing(api: Api, workspaceId: string, on: boolean): { analysing: number; total: number } | null {
  const [found, setFound] = useState<{ analysing: number; total: number } | null>(null);
  useEffect(() => {
    if (!on) { setFound(null); return undefined; }
    let live = true;
    let timer = 0;
    const look = async () => {
      window.clearTimeout(timer);
      if (document.hidden) { timer = window.setTimeout(() => void look(), FOLLOW_MS); return; }
      try {
        const totals = totalsOf(await api<SongsStatus>('/hosted/songs', {}, workspaceId));
        if (!live) return;
        const analysing = totals.waiting + totals.running;
        setFound({ analysing, total: totals.total });
        if (analysing > 0) timer = window.setTimeout(() => void look(), FOLLOW_MS);
      } catch {
        // a convenience: the Library shows every song either way
      }
    };
    void look();
    return () => { live = false; window.clearTimeout(timer); };
  }, [api, workspaceId, on]);
  return found;
}

/** Songs were added: what happens to them now, and the way on. */
export function UploadNext({ api, workspaceId, added, links, librarySongs }: {
  api: Api;
  workspaceId: string;
  /** Songs this list added. */
  added: number;
  /** False inside an organisation's venue, whose own pages come next. */
  links: boolean;
  /** Songs already in the library, where the account says. */
  librarySongs: number | null;
}) {
  const studio = links && flagListed('cloud.hosted_render');
  const now = useAnalysing(api, workspaceId, studio && added > 0);
  if (added <= 0) return null;
  const count = now && now.analysing > 0 ? now.analysing : null;
  const words = !studio
    ? `${added === 1 ? 'It is' : 'They are'} in your cloud library now.`
    : now && now.analysing === 0
      ? `${added === 1 ? 'Your song is' : 'Your songs are'} analysed and in your Library.`
      : `SelectaDJ is analysing ${count === null ? (added === 1 ? 'your song' : 'your songs') : songs(count)}. ${count === 1 || (count === null && added === 1) ? 'It appears' : 'They appear'} in your Library as each one is ready.`;
  const enough = (now?.total ?? (librarySongs ?? 0) + added) >= BROWSER_MIX_NEEDS;
  return (
    <div className="up-note up-next" data-tone="ok" role="status">
      <Icon name="check" size="toolbar" />
      <p>{words}</p>
      {links && <LinkIfThere to="/library" className="button">Open your Library</LinkIfThere>}
      {links && enough && <LinkIfThere to="/mixes" className="button">Make a Mix</LinkIfThere>}
    </div>
  );
}
