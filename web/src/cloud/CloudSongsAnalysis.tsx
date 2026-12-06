import { useEffect, useRef, useState } from 'react';
import { PageLink } from '../shell/PageLink';
import { Meter } from '../ui/Meter';
import { resetWords, type Api } from './api';
import { LIBRARY_CHANGED_EVENT } from './cloudLibraryMedia';
import { allowanceWords, songsMoving, stillWords, timeLeft, totalsOf, type SongsStatus } from './hosted/hostedWords';

/** cloud.one_shell: where the cloud studio is with this account's uploaded songs, under the
 * shared mixer on Make a Mix, as the older Make a Mix card said it. It asks once for anything not
 * analysed yet (POST /api/hosted/songs/prepare, as the card did on opening), then follows the
 * count while songs wait or run. A mix never waits for it: the shared player blends songs in this
 * browser as they play, and says so here. Nothing at all once every song is analysed, when the
 * account has no uploads, or when the answer cannot be read. */

const FOLLOW_MS = 5000;
export const PLAYS_MEANWHILE = 'You can make a mix and play it now: SelectaDJ blends your songs in this browser as they play.';

export function CloudSongsAnalysis({ api, workspaceId, upload }: {
  api: Api;
  workspaceId: string;
  /** the uploads place (its address and its name on this account), where songs that could not be
   * analysed are listed with Try again */
  upload: { path: string; label: string } | null;
}) {
  const [songs, setSongs] = useState<SongsStatus | null>(null);
  const progress = useRef({ done: -1, at: Date.now() });
  useEffect(() => {
    let live = true;
    let timer = 0;
    const look = async (first: boolean) => {
      window.clearTimeout(timer);
      // a tab out of view asks nothing, and looks again once it is back
      if (!first && document.hidden) { timer = window.setTimeout(() => void look(false), FOLLOW_MS); return; }
      try {
        const found = first
          ? await api<SongsStatus>('/hosted/songs/prepare', { method: 'POST', body: '{}' }, workspaceId)
          : await api<SongsStatus>('/hosted/songs', {}, workspaceId);
        if (!live) return;
        const totals = totalsOf(found);
        if (totals.done + totals.failed !== progress.current.done) progress.current = { done: totals.done + totals.failed, at: Date.now() };
        setSongs(found);
        // followed only while something is still to do
        if (totals.running + totals.waiting > 0) timer = window.setTimeout(() => void look(false), FOLLOW_MS);
      } catch {
        // a convenience: Make a Mix works without it
      }
    };
    void look(true);
    const changed = () => void look(false);
    window.addEventListener(LIBRARY_CHANGED_EVENT, changed);
    return () => { live = false; window.clearTimeout(timer); window.removeEventListener(LIBRARY_CHANGED_EVENT, changed); };
  }, [api, workspaceId]);

  if (!songs) return null;
  const totals = totalsOf(songs);
  const analysing = totals.running + totals.waiting;
  if (totals.total === 0 || (analysing === 0 && totals.failed === 0)) return null;
  const moving = songsMoving(songs, progress.current.at, Date.now());
  // today's analysis allowance is used: the waiting songs start after it resets, nothing is lost
  const allowance = songs.allowance_used ? allowanceWords(songs.allowance_used, (at) => resetWords(at, 'day')) : null;
  return (
    <div className="page cloud-songs-analysis">
      <section className="boxed stack" aria-labelledby="cloud-songs-analysis-title">
        <h2 id="cloud-songs-analysis-title" className="visually-hidden">Your cloud library songs</h2>
        {analysing > 0 && (
          <>
            <Meter
              label="Analysing your cloud library songs"
              value={totals.done + totals.failed}
              max={totals.total}
              valueText={`${totals.done} of ${totals.total} songs`}
              detail={allowance ? undefined : timeLeft(songs.estimate_s, moving) ?? stillWords(songs.waiting_for)}
            />
            {allowance && <p className="hint" role="status">{allowance}</p>}
            <p className="hint">{PLAYS_MEANWHILE}</p>
          </>
        )}
        {totals.failed > 0 && (
          <p className="hint">
            {totals.failed === 1 ? 'A song could not be analysed.' : `${totals.failed} songs could not be analysed.`}{' '}
            {upload ? <PageLink to={upload.path}>See why and try again on {upload.label}</PageLink> : 'It still plays, and SelectaDJ blends it in this browser.'}
          </p>
        )}
      </section>
    </div>
  );
}
