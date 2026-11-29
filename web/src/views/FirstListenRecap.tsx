import { useEffect, useId, useState } from 'react';
import type { MixItem } from '../api';
import { flagOn } from '../flags';
import type { NowState } from '../player';
import { blendsBeforeVisit, blendsThisVisit, FIRST_BLENDS_OPEN, recapLines, recapOf, recapSeen, rememberRecapSeen, useFirstListenChanges } from './firstListen';
import type { View, ViewProps } from './shared';
import { useFeelPart } from './feelBits';

/** The first-listen recap (T-20261126-aa2d, flag `listen.first_recap`). People remember a session by
 * its best moment and its ending, so a member's first listen ends on what it really was: the best
 * blend, any lyric links heard and how many songs flowed, with a way to keep listening.
 *
 * It shows when the music stops after at least one blend, or pauses after two, on a device still in
 * its first blends. Every number comes from blends the player reported as heard to their end
 * (views/firstListen.ts); nothing is estimated and nothing is sold here. It never takes focus,
 * never starts or stops sound by itself and shows on one visit per device. When the music carries
 * on it steps aside, and comes back once, with the final numbers, when the mix ends. The pattern
 * is rooms/RoomRecap.tsx: a title and plain lines. */

/** Paused after this many blends counts as stopping after some. */
export const PAUSE_AFTER = 2;

export function FirstListenRecap({ now, mix, player, setView }: {
  now: NowState;
  mix: MixItem[];
  player: Pick<ViewProps['player'], 'togglePause' | 'playFrom'>;
  setView: (view: View) => void;
}) {
  const on = flagOn('listen.first_recap');
  useFirstListenChanges();
  const title = useId();
  const moments = useFeelPart('moments');
  // seen on an earlier visit, or the device was past its first blends when this visit began
  const [eligible] = useState(() => !recapSeen() && blendsBeforeVisit() < FIRST_BLENDS_OPEN);
  const [shown, setShown] = useState(false);
  const [closed, setClosed] = useState(false);
  // the music carried on after the recap showed: a later pause says nothing, the end of the mix does
  const [carriedOn, setCarriedOn] = useState(false);
  const heard = blendsThisVisit();
  const stopped = now.phase === 'idle' && heard.length >= 1;
  const paused = now.phase === 'paused' && heard.length >= PAUSE_AFTER;

  useEffect(() => {
    if (!on || !eligible || closed) return;
    if (!shown && (stopped || paused)) {
      setShown(true);
      // seeing it once is enough: it does not come back on a later visit
      rememberRecapSeen();
    }
    if (shown && now.phase === 'playing') setCarriedOn(true);
  }, [on, eligible, closed, shown, stopped, paused, now.phase]);

  if (!on || !eligible || !shown || closed || now.phase === 'playing' || now.phase === 'loading') return null;
  if (now.phase === 'paused' && carriedOn) return null;
  const [heading, ...lines] = recapLines(recapOf(mix, heard), blendsBeforeVisit() === 0);
  const ended = now.phase === 'idle';
  return (
    <aside className="notice first-recap" role="status" aria-labelledby={title} data-first-recap="" data-arrive={moments ? '' : undefined}>
      <h2 id={title} className="eyebrow">{heading}</h2>
      <ul>{lines.map((line) => <li key={line} dir="auto">{line}</li>)}</ul>
      <div className="row wrap">
        {ended ? (
          <>
            <button type="button" className="primary" onClick={() => { setClosed(true); setView('Mixes'); }}>Make another mix</button>
            {mix.length > 0 && <button type="button" onClick={() => { setClosed(true); void player.playFrom(0); }}>Play this one again</button>}
          </>
        ) : (
          <button type="button" className="primary" onClick={() => { setClosed(true); void player.togglePause(); }}>Keep listening</button>
        )}
        <button type="button" className="quiet" onClick={() => setClosed(true)}>Close</button>
      </div>
    </aside>
  );
}
