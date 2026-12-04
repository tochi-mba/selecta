import { type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent, ReactNode, RefObject, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { flushSync } from 'react-dom';
import { MixItem } from '../api';
import { registerBeatTarget } from '../feel/beatBus';
import { tick } from '../feel/haptics';
import { INDICATOR_CLASS, useSlidingIndicator } from '../feel/indicator';
import { feelOn, onFeelChange, type FeelPart } from '../feel/root';
import { motionMs, usePresence } from '../ui/exitMotion';
import { nudgeLowPower } from '../ui/lowPower';
import { CoverArt } from '../views/CoverArt';
import { useFlags } from '../flags';
import { NowState } from '../player';
import { PlayerLike } from '../playerContract';
import { savedScroll, useLocationText } from '../router';
import { isRailChosen, setPrefs, usePrefs } from '../state/prefs';
import { useUnseenActivity } from '../state/activity';
import { attentionWords, jobAttention, useJobsStatus } from '../state/jobs';
import { announce, Drawer, LiveRegion } from '../ui/controls';
import { Icon, type IconName } from '../ui/Icon';
import { playLabel, SEAM_LABEL, songArtist, songTitle, timeLabel, transportClock } from '../audio/transportWords';
import { heardClock } from '../engine/playMap';
import { pageStart } from '../ui/focusReturn';
import { ThemeMenu } from '../ui/ThemeChoice';
import { Toaster } from '../ui/toasts';
import { startKeycaps } from '../ui/keycaps';
import { aboutOf, classicDestinations, describeRoute, destinationOf, destinationsFor, type MoreDestination, type ShellMode, type ShellRoute, workspaceTabs } from './manifest';
import { PageLink } from './PageLink';
import { supportHref } from '../support';
import { useMusicFeel } from '../feel/useMusicFeel';
import { LucyHeaderPill } from '../views/LucyHeaderPill';

export { PageLink };

// A seek, loading transition or missing duration must never render NaN/Infinity
// into the fixed mini-player or alter the transport's layout.
export const clock = transportClock;

export function VolumeControl({ player, now }: { player: PlayerLike; now: NowState }) {
  return (
    <div className="volume">
      <button
        className="icon"
        aria-label={now.volume === 0 ? 'Restore sound at 50 percent' : now.muted ? 'Unmute' : 'Mute'}
        aria-pressed={now.muted || now.volume === 0}
        title={now.volume === 0 ? 'Restore sound at 50 percent' : now.muted ? 'Unmute' : 'Mute'}
        onClick={() => player.toggleMute()}
      >
        <Icon name={now.muted || now.volume === 0 ? 'muted' : 'volume'} />
      </button>
      <input
        type="range"
        aria-label="Volume"
        aria-valuetext={now.muted ? 'Muted' : now.volume === 0 ? 'Silent, 0 percent' : `${Math.round(now.volume * 100)} percent`}
        min={0}
        max={100}
        value={Math.round((now.muted ? 0 : now.volume) * 100)}
        onChange={(event) => player.setVolume(Number(event.target.value) / 100)}
      />
    </div>
  );
}

/** The song that's playing, on every page but the one that's all about it. It only presents the
 * player. The player itself lives above every page, so nothing here can start or stop the music by
 * appearing or going away. */
function MiniPlayer({ player, now, song, hasNext, onRequests, waiting, cloud, closing, boxRef, note }: { player: PlayerLike; now: NowState; song: MixItem; hasNext: boolean; onRequests: () => void; waiting: number; cloud: boolean; closing: boolean; boxRef: RefObject<HTMLElement | null>; note?: ReactNode }) {
  // planner.song_edits: a song that plays an edit counts its heard seconds (engine/playMap.ts)
  const heard = heardClock(now);
  const progress = heard.length > 0 && Number.isFinite(heard.time) ? Math.min(Math.max(heard.time / heard.length, 0), 1) : 0;
  const on = useFlags();
  // ADR-0477: the cover, the glowing head and the beat targets exist only while their part of the
  // feel is on, so with the flags off the bar is exactly what it was
  const music = useFeel('music');
  const lit = useFeel('depth');
  const moving = useFeel('motion');
  const showArt = cloud && (lit || moving);
  const art = useRef<HTMLSpanElement>(null);
  const title = useRef<HTMLElement>(null);
  const ring = useRef<HTMLSpanElement>(null);
  const edge = useRef<HTMLSpanElement>(null);
  const swipe = useRef<{ id: number; x: number; y: number } | null>(null);
  useEffect(() => (music && ring.current ? registerBeatTarget(ring.current, 'ring') : undefined), [music]);
  useEffect(() => (music && edge.current ? registerBeatTarget(edge.current, 'edge') : undefined), [music]);
  // pressing the song carries its cover and title into Listen; the page there names its own pair
  const share = () => {
    const pairs: [Element, string][] = [];
    if (art.current) pairs.push([art.current, 'player-art']);
    if (title.current) pairs.push([title.current, 'page-title']);
    return pairs;
  };
  const startSwipe = (event: ReactPointerEvent<HTMLElement>) => {
    if (event.pointerType !== 'touch' || !event.isPrimary) return;
    if ((event.target as Element | null)?.closest('button, input')) return;
    swipe.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
  };
  const endSwipe = (event: ReactPointerEvent<HTMLElement>) => {
    const start = swipe.current;
    swipe.current = null;
    if (!start || start.id !== event.pointerId) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;
    if (dy <= -36 && Math.abs(dy) > Math.abs(dx) * 1.2) {
      tick();
      boxRef.current?.querySelector<HTMLAnchorElement>('a.mini-song')?.click();
    } else if (dx <= -56 && Math.abs(dx) > Math.abs(dy) * 1.5 && hasNext && now.phase !== 'loading') {
      tick();
      void player.next();
    }
  };
  // while leaving, the bar gives its shared names up, so Listen's cover and title are the only ones
  const unnamed = closing ? { viewTransitionName: 'none' } : undefined;
  return (
    <aside
      ref={boxRef}
      className="mini"
      aria-hidden={closing || undefined}
      inert={closing || undefined}
      aria-label={now.inSeam ? 'Playing transition' : now.phase === 'paused' ? 'Paused playback' : now.phase === 'loading' ? 'Loading playback' : 'Now playing'}
      onPointerDown={startSwipe}
      onPointerUp={endSwipe}
      onPointerCancel={() => { swipe.current = null; }}
    >
      <i className="mini-progress" style={{ transform: `scaleX(${progress})` }} aria-hidden="true" />
      {lit && <i className="mini-head" aria-hidden="true"><i style={{ transform: `translateX(${progress * 100}%)` }} /></i>}
      <span ref={edge} data-beat="edge" aria-hidden="true" />
      <span className="mini-play">
        <span ref={ring} data-beat="ring" aria-hidden="true" />
        <button
          className="round"
          aria-busy={now.phase === 'loading' || undefined}
          data-working={now.phase === 'loading' || undefined}
          onClick={() => void player.togglePause()}
          title={playLabel(now.phase)}
          aria-label={playLabel(now.phase)}
        >
          {/* keyed, so the new glyph turns in where the old one was (feel-glyph-swap) */}
          <Icon key={now.phase === 'playing' ? 'pause' : 'play'} name={now.phase === 'playing' ? 'pause' : 'play'} />
        </button>
      </span>
      <PageLink to="/listen" className="mini-song" title={`${songTitle(song)} - ${songArtist(song)}`} share={share}>
        {showArt && <span ref={art} className="mini-art" data-vt={closing ? undefined : 'player-art'} style={unnamed}><CoverArt seed={song.song_id} songId={song.song_id} size="small" /></span>}
        <b key={song.song_id} ref={title} style={unnamed} title={song.title} dir="auto">{songTitle(song)}</b>
        <span title={song.artist} dir="auto">{songArtist(song)} · {timeLabel(heard.time, heard.length)}{now.inSeam ? ` · ${SEAM_LABEL}` : ''}</span>
        {/* UF-0373-08: an interrupted output, a lost device or a song that won't load is said here
            too, so the reason the music stopped is visible on every page, not only on Listen */}
        {now.notice && now.phase !== 'playing' && <span className="mini-notice" role="status">{now.notice}</span>}
      </PageLink>
      {note && <div className="mini-note">{note}</div>}
      <button className="mini-next" disabled={now.phase === 'loading' || !hasNext} onClick={() => void player.next()} aria-label="Next song" title="Next song"><Icon name="next" /></button>
      {on('requests') && (
        <button className="mini-requests" onClick={onRequests} aria-label={waiting ? `Requests, ${waiting} waiting` : 'Requests'}>
          Request<span className="count" aria-hidden={!waiting}>{waiting || '\u00a0'}</span>
        </button>
      )}
      {player.canSetVolume !== false && <div className="mini-volume"><VolumeControl player={player} now={now} /></div>}
    </aside>
  );
}

/** Where this page sits, and the things you can reach from anywhere. */
function ContextBar({ route, onCommands, onActivity, onHelp, onRequests, waiting, palette, status }: { route: ShellRoute; onCommands: () => void; onActivity: () => void; onHelp: () => void; onRequests: () => void; waiting: number; palette: boolean; status?: ReactNode }) {
  const { crumbs } = describeRoute(route);
  const unseen = useUnseenActivity();
  const { jobs } = useJobsStatus();
  const attention = jobAttention(jobs);
  const on = useFlags();
  const bar = useRef<HTMLElement>(null);
  const headerKey = `${crumbs.map((c) => c.label).join('/')}|${waiting}|${attention}|${unseen}|${palette}|${Boolean(status)}`;
  useHeaderBlock(bar, headerKey);
  // S4-0092-09: a new blocker is said once, on whatever page is open; a count that falls is not news
  const heard = useRef(0);
  const speak = on('app.attention_announce');
  useEffect(() => {
    if (speak && attention > heard.current) announce(attentionWords(jobs));
    heard.current = attention;
  }, [attention, jobs, speak]);
  // a count that rises is news: its badge pops and the bell rings once (re-keyed to replay)
  const rang = useRise(unseen);
  const asked = useRise(waiting);
  useThemeReveal(bar);
  const barLit = useFeel('depth');
  const barMoves = useFeel('motion');
  useBarScroll(bar, barLit || barMoves);
  return (
    <header className="context-bar" ref={bar}>
      <nav className="crumbs" aria-label="Breadcrumb">
        <ol>
          {crumbs.map((crumb, index) => (
            <li key={crumb.label}>
              {crumb.path && index < crumbs.length - 1
                ? <PageLink to={crumb.path}>{crumb.label}</PageLink>
                : <span aria-current="page">{crumb.label}</span>}
            </li>
          ))}
        </ol>
      </nav>
      {status && <div className="context-status">{status}</div>}
      <div className="context-actions">
        <LucyHeaderPill />
        {palette && on('app.command_palette') && (
          <button className="context-button palette-button" onClick={onCommands} title="Search and commands (Ctrl K)">
            <Icon name="search" /><span className="context-label">Search</span><kbd className="context-label">Ctrl K</kbd>
          </button>
        )}
        {on('requests') && (
          <button className="context-button context-request context-counted" onClick={onRequests} aria-label={waiting ? `Requests, ${waiting} waiting` : 'Requests'} title={on('app.shortcuts') ? 'Request a song (R)' : 'Request a song'}>
            <Icon name="request" />{waiting ? <span key={asked} className={asked ? 'count feel-pop' : 'count'}>{waiting}</span> : null}
          </button>
        )}
        {on('app.theme_choice') && <ThemeMenu />}
        {on('app.activity') && (
          <button className="context-button context-counted" onClick={onActivity} aria-label={unseen ? `Activity, ${unseen} new` : 'Activity'} title="Activity and Undo">
            <Icon key={`bell-${rang}`} name="bell" className={rang ? 'feel-ring' : undefined} />{unseen ? <span key={`count-${rang}`} className={rang ? 'count feel-pop' : 'count'}>{unseen}</span> : null}
          </button>
        )}
        {attention > 0 && (
          <PageLink className="context-button health-attention" to="/workshop" aria-label={`Workspace, ${attention} ${attention === 1 ? 'item needs' : 'items need'} your attention`} title="Workspace needs your attention">
            <Icon name="warning" /><span className="count">{attention}</span>
          </PageLink>
        )}
        {on('app.shortcuts') && <button className="context-button context-help" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)" onClick={onHelp}><Icon name="help" /></button>}
      </div>
    </header>
  );
}

/** MP-0274-06: publishes the context bar's real height as --header-block. Crumbs wrap on a phone and at
 * high zoom, so a fixed number would let the editor scope, Listen's side column and Lucy's tabs pin
 * underneath the bar. Removed again when the bar goes (the Stage), which falls back to --header-height.
 * Measured again in the same commit whenever the bar itself renders: a count or the Workspace warning
 * arriving can wrap the crumbs, and a ResizeObserver only reports that a frame later, long enough for
 * the pinned scope to sit 18px under the taller bar (MP-0274-06 at 768px). The observer still catches
 * what React doesn't render: the window, the theme menu, fonts. */
function measureHeaderBlock(element: HTMLElement) {
  const root = document.documentElement;
  // EX-0115-04: in a very short window the bar scrolls away with the page, so nothing pins under it
  const pinned = getComputedStyle(element).position === 'sticky';
  const value = `${pinned ? Math.ceil(element.getBoundingClientRect().height) : 0}px`;
  if (root.style.getPropertyValue('--header-block') !== value) root.style.setProperty('--header-block', value);
}

function useHeaderBlock(bar: { current: HTMLElement | null }, depsKey: string) {
  useLayoutEffect(() => {
    if (bar.current) measureHeaderBlock(bar.current);
  }, [bar, depsKey]);
  useEffect(() => {
    const element = bar.current;
    const root = document.documentElement;
    if (!element) return;
    const measure = () => measureHeaderBlock(element);
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(element);
    // zooming or a shorter window can unpin the bar without changing its size
    window.addEventListener('resize', measure);
    return () => {
      window.removeEventListener('resize', measure);
      observer?.disconnect();
      root.style.removeProperty('--header-block');
    };
  }, [bar]);
}

/** Whether one part of the feel is on now, kept current as the flags, the motion choice and low power
 * change, so the shell draws a feel-only element exactly while its part is on. */
function useFeel(part: FeelPart): boolean {
  return useSyncExternalStore(onFeelChange, () => feelOn(part), () => false);
}

/** Counts the times `count` has risen. A badge keyed by it pops again on each rise; a count that
 * falls or holds is not news, so nothing replays then. */
function useRise(count: number): number {
  const last = useRef(count);
  const rises = useRef(0);
  if (count > last.current) rises.current += 1;
  last.current = count;
  return rises.current;
}

/** ADR-0477 (plan 3.0 "Scrolling", 3.2 "Context bar"): once the page scrolls under the context bar
 * the bar turns to glass (`data-scrolled`), and once the page's own title has gone up under it the
 * bar's last crumb, which names the same page, takes the title's place (`data-condensed`), so the
 * name of the page never leaves the screen. One passive scroll listener, folded into a frame, that
 * writes an attribute only when its answer changes; nothing listens while the feel is off. */
function useBarScroll(bar: { current: HTMLElement | null }, wanted: boolean) {
  useEffect(() => {
    const element = bar.current;
    if (!element || !wanted) return undefined;
    let frame = 0;
    let title: HTMLElement | null = null;
    const look = () => {
      frame = 0;
      element.toggleAttribute('data-scrolled', window.scrollY > 0);
      if (!title?.isConnected) title = element.closest('.content')?.querySelector<HTMLElement>('main h1, h1') ?? null;
      const under = title ? title.getBoundingClientRect().bottom <= element.getBoundingClientRect().bottom : false;
      element.toggleAttribute('data-condensed', under && window.scrollY > 0);
    };
    const later = () => { if (!frame) frame = window.requestAnimationFrame(look); };
    look();
    window.addEventListener('scroll', later, { passive: true });
    return () => {
      window.removeEventListener('scroll', later);
      window.cancelAnimationFrame(frame);
      element.removeAttribute('data-scrolled');
      element.removeAttribute('data-condensed');
    };
  }, [bar, wanted]);
}

type RevealDocument = Document & { startViewTransition?: (update: () => void) => { finished?: Promise<unknown> } | undefined };

/** ADR-0477: choosing a theme from the bar's theme menu spreads the new colours out in a circle from
 * the theme button, by a view transition (styles/feel-shell.css feel-theme-reveal). The menu itself
 * is unchanged: its press is held for one frame while the old look is captured, then pressed again
 * inside the transition. With motion off, without the API or while a page transition runs, the
 * press goes straight through and the theme changes at once, as before. */
function useThemeReveal(bar: { current: HTMLElement | null }) {
  useEffect(() => {
    const element = bar.current;
    if (!element) return;
    let replaying = false;
    let transitioning = false;
    const choose = (event: MouseEvent) => {
      if (replaying) return;
      const item = (event.target as Element | null)?.closest?.('.theme-menu [role="menuitemradio"]');
      const doc = document as RevealDocument;
      const root = document.documentElement;
      if (!(item instanceof HTMLElement) || item.getAttribute('aria-checked') === 'true') return;
      if (transitioning || !feelOn('motion') || typeof doc.startViewTransition !== 'function' || root.dataset.nav) return;
      const from = (item.closest('.theme-menu')?.querySelector(':scope > button') ?? item).getBoundingClientRect();
      root.style.setProperty('--feel-reveal-x', `${Math.round(from.left + from.width / 2)}px`);
      root.style.setProperty('--feel-reveal-y', `${Math.round(from.top + from.height / 2)}px`);
      event.stopPropagation();
      event.preventDefault();
      const press = () => {
        if (!item.isConnected) return;
        replaying = true;
        try { flushSync(() => item.click()); } finally { replaying = false; }
      };
      const done = () => {
        transitioning = false;
        delete root.dataset.themeReveal;
      };
      transitioning = true;
      root.dataset.themeReveal = '';
      try {
        const finished = doc.startViewTransition(press)?.finished;
        if (finished) finished.then(done, done);
        else done();
      } catch {
        // a browser that refuses still gets the theme
        done();
        press();
      }
    };
    element.addEventListener('click', choose, true);
    return () => element.removeEventListener('click', choose, true);
  }, [bar]);
}

/** Three bars beside Listen's icon while a song plays, moved by the beat bus from the measured audio
 * (ADR-0477 rule 4). Decoration: the link keeps its own name. */
function PlayingBars() {
  const bars = useRef<HTMLSpanElement>(null);
  useEffect(() => (bars.current ? registerBeatTarget(bars.current, 'bars') : undefined), []);
  return <span ref={bars} className="nav-bars" data-playing-bars="" aria-hidden="true"><i /><i /><i /></span>;
}

/** Whether the rail has been drawn once in this visit (see RailList). */
let railArrived = false;

/** The rail's list of places, with one mark that slides to the current place (feel/indicator.ts).
 * Its own component, so the mark is measured whenever the list is drawn, the Stage's return too.
 * A press on a place gives a phone's small tick. */
function RailList({ children }: { children: ReactNode }) {
  const list = useRef<HTMLUListElement>(null);
  useSlidingIndicator(list, 'a[aria-current="page"], button[aria-current="page"]');
  // ADR-0477: the first time the app's frame is drawn in a visit (after sign-in or set-up), its
  // places come in one after another (styles/feel-shell.css). Never again in the same visit: the
  // rail is passed hundreds of times a day, and the Stage's return must not replay it.
  useLayoutEffect(() => {
    const node = list.current;
    if (railArrived || !node) return;
    railArrived = true;
    if (!feelOn('motion')) return;
    node.setAttribute('data-feel-first', '');
    [...node.children].filter((item) => !item.classList.contains(INDICATOR_CLASS))
      .forEach((item, index) => (item as HTMLElement).style.setProperty('--i', String(index)));
  }, []);
  return (
    <ul ref={list} data-indicator-shape="fill" onClick={(event) => { if ((event.target as Element).closest('a, button')) tick(); }}>
      {children}
      <li className={INDICATOR_CLASS} aria-hidden="true" />
    </ul>
  );
}

/** Hands `found` what `look` returns as soon as it returns something: at once if it's already there,
 * otherwise on the first DOM change that brings it, giving up after `limit` ms. A page that arrives in
 * a lazy chunk or after a read is waited for, not raced. Returns a function that stops looking. */
export function whenShown<T>(look: () => T | null | undefined | false, found: (value: T) => void, limit = 3000): () => void {
  const already = look();
  if (already) {
    found(already);
    return () => {};
  }
  if (typeof MutationObserver === 'undefined') return () => {};
  let done = false;
  const observer = new MutationObserver(() => {
    if (done) return;
    const value = look();
    if (!value) return;
    stop();
    found(value);
  });
  const timer = window.setTimeout(() => stop(), limit);
  function stop() {
    if (done) return;
    done = true;
    observer.disconnect();
    window.clearTimeout(timer);
  }
  observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['aria-busy', 'hidden', 'class', 'style'] });
  return stop;
}

/** The page's own main heading once the page itself is there: not the loading fallback's, which is
 * replaced a moment later and would take focus with it. */
function pageHeading(container: HTMLElement | null): HTMLElement | null {
  if (!container?.isConnected) return null;
  const start = pageStart();
  if (!start || start === container || start.closest('[aria-busy="true"]')) return null;
  return start;
}

const SOMEONE_SCROLLS = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const;

/** Scrolls to `target`, and again as the page grows, until it gets there: Back to a page whose rows
 * are still arriving would otherwise stop short wherever the page ended at that moment. Anyone who
 * scrolls, taps or types in the meantime wins straight away. */
function restoreScroll(target: number): () => void {
  window.scrollTo?.(0, target);
  if (target <= 0) return () => {};
  const arrived = () => Math.abs(window.scrollY - target) <= 1;
  let stopLooking = () => {};
  const leave = () => {
    stopLooking();
    for (const kind of SOMEONE_SCROLLS) window.removeEventListener(kind, leave);
  };
  for (const kind of SOMEONE_SCROLLS) window.addEventListener(kind, leave, { passive: true });
  stopLooking = whenShown(() => {
    if (!arrived()) window.scrollTo?.(0, target);
    return arrived();
  }, leave);
  return leave;
}

/** Keeps everything fixed to the bottom above an on-screen keyboard, or out of its way, by working out
 * how much of the window the keyboard is covering. The first screen uses it too (MI-0141-07). */
export function useKeyboardInset() {
  useEffect(() => {
    const view = window.visualViewport;
    if (!view) return;
    const root = document.documentElement;
    let keyboardWasOpen = false;
    let focusFrame = 0;
    const measure = () => {
      const covered = Math.max(window.innerHeight - view.height - view.offsetTop, 0);
      const focused = document.activeElement as HTMLElement | null;
      const editing = !!focused?.matches('input:not([type="button"]):not([type="submit"]):not([type="checkbox"]):not([type="radio"]), textarea, select, [contenteditable="true"]');
      // The visual viewport also shrinks on pinch zoom. Only a focused editor
      // may invoke keyboard-yield, otherwise zoom can incorrectly hide navigation.
      const keyboardOpen = editing && covered > 120 && view.scale <= 1.1;
      root.style.setProperty('--keyboard-inset', `${Math.round(keyboardOpen ? covered : 0)}px`);
      if (keyboardOpen) root.dataset.keyboard = 'open';
      else delete root.dataset.keyboard;
      if (keyboardOpen && !keyboardWasOpen) {
        // Let the new viewport/insets settle before revealing the active form control.
        const focused = document.activeElement as HTMLElement | null;
        if (focused?.matches('input, textarea, select, [contenteditable="true"]')) {
          focusFrame = window.requestAnimationFrame(() => {
            if (focused.isConnected) focused.scrollIntoView({ block: 'nearest' });
          });
        }
      }
      keyboardWasOpen = keyboardOpen;
    };
    measure();
    view.addEventListener('resize', measure);
    view.addEventListener('scroll', measure);
    return () => {
      view.removeEventListener('resize', measure);
      view.removeEventListener('scroll', measure);
      window.cancelAnimationFrame(focusFrame);
      root.style.removeProperty('--keyboard-inset');
      delete root.dataset.keyboard;
    };
  }, []);
}

const TABLET_PORTRAIT = '(min-width: 761px) and (max-width: 1024px)';

function useTabletPortrait(): boolean {
  const [narrow, setNarrow] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia(TABLET_PORTRAIT).matches
      : false,
  );
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(TABLET_PORTRAIT);
    setNarrow(media.matches);
    const update = () => setNarrow(media.matches);
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  return narrow;
}

export function Shell({
  route,
  player,
  now,
  song,
  showPlayer,
  hasMix,
  hasNext,
  stage,
  waitingRequests,
  onRequests,
  onHelp,
  onCommands = () => {},
  onActivity = () => {},
  banner,
  children,
  mode = 'local',
  more = [],
  account,
  status,
  next,
  playerNote,
}: {
  route: ShellRoute;
  player: PlayerLike;
  now: NowState;
  song?: MixItem;
  /** The song after `song`, so the ambient hue can travel during a real hand-over (ADR-0477). */
  next?: MixItem;
  showPlayer: boolean;
  hasMix: boolean;
  hasNext?: boolean;
  stage: boolean;
  waitingRequests: number;
  onRequests: () => void;
  onHelp: () => void;
  onCommands?: () => void;
  onActivity?: () => void;
  banner?: ReactNode;
  children: ReactNode;
  /** ADR-0462: which world this shell serves. Local is the default and renders exactly as before. */
  mode?: ShellMode;
  /** Cloud only: the account-shaped places the manifest puts behind More (ADR-0463). */
  more?: readonly MoreDestination[];
  /** Cloud only: who is signed in, shown at the foot of the side bar with Sign out in plain sight. */
  account?: ShellAccount;
  /** Cloud only: one compact live status for the top bar (an open room), never a page banner. */
  status?: ReactNode;
  /** Cloud only (cloud.page_layout): a line about the music shown in the mini player itself. */
  playerNote?: ReactNode;
}) {
  const place = useLocationText().split('?')[0];
  const content = useRef<HTMLDivElement>(null);
  const first = useRef(true);
  const [moreOpen, setMoreOpen] = useState(false);
  // MP-0282-04: on a phone the Workspace warning is a dot on More, not one more button in the top bar
  const attention = jobAttention(useJobsStatus().jobs);
  const prefs = usePrefs();
  const on = useFlags();
  useKeyboardInset();
  // the shortcuts list's keycaps light while their key is held (ui/keycaps.ts)
  useEffect(() => startKeycaps(), []);
  useMusicFeel({ player, now, song, next });
  // playback starting and a new page are the heavy moments: a struggling device is noticed then
  const playing = now.phase === 'playing';
  useEffect(() => { if (playing) nudgeLowPower(); }, [playing]);
  useEffect(() => { nudgeLowPower(); }, [place]);
  const bars = useFeel('music') && playing;
  const tabletPortrait = useTabletPortrait();
  const collapsed = isRailChosen() ? prefs.railCollapsed : (prefs.railCollapsed || tabletPortrait);
  // the rail's width springs while its words fade in; only the rail moves, the page takes its new
  // place at once, because sliding the page's margin would lay it out again every frame
  const [railMove, setRailMove] = useState<'opening' | 'closing' | null>(null);
  useEffect(() => {
    if (!railMove) return;
    const timer = window.setTimeout(() => setRailMove(null), motionMs('--motion-spring-snappy', 320) + 80);
    return () => window.clearTimeout(timer);
  }, [railMove, collapsed]);

  // A new page starts at the top with focus on its heading, and says where you are. Back and Forward
  // return to where you were. The history entry itself says which: a page left by navigating away
  // carries the scroll it was left at, and a new entry carries none. (A popstate flag set in a listener
  // was read too late: the router's own listener renders the new page, effects included, first.)
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    const container = content.current;
    const stopScroll = restoreScroll(savedScroll());
    // focus never drops to the body while the page arrives; the heading takes it once it's painted.
    // Someone already typing in the new page (the '/' shortcut's search box) keeps their place.
    const typing = document.activeElement?.matches('input, textarea, select, [contenteditable="true"]') && container?.contains(document.activeElement);
    if (!typing) container?.focus({ preventScroll: true });
    const stopFocus = whenShown(() => pageHeading(container), (heading) => {
      const now = document.activeElement;
      if (!now || now === document.body || now === container) heading.focus({ preventScroll: true });
    });
    announce(`${describeRoute(route).title} page`);
    return () => {
      stopScroll();
      stopFocus();
    };
  }, [place]);

  // the shape of the frame lives in one place, on the root, so everything is measured from the same numbers
  const withPlayer = showPlayer && !!song && !stage;
  // The mini player can leave (ui/exitMotion.ts): it stays drawn, inert, while it sinks, and the
  // page keeps its room until it has gone, so nothing slides under a bar that is still there.
  // Without an exit animation it goes in the same frame, as before.
  const dock = usePresence<HTMLElement>(withPlayer, '--motion-exit-drawer');
  const lastSong = useRef(song);
  if (song) lastSong.current = song;
  const dockSong = song ?? lastSong.current;
  const playerShown = withPlayer || dock.present;
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.player = playerShown ? 'on' : 'off';
    root.dataset.rail = collapsed ? 'collapsed' : 'open';
    if (stage) root.dataset.stage = 'on';
    else delete root.dataset.stage;
  }, [playerShown, collapsed, stage]);
  // Cloud's shared look (styles/cloud-ui.css) also reaches what is drawn outside the frame: dialogs,
  // drawers and toasts. Local mode never carries the mark, so it is exactly as it was.
  useEffect(() => {
    if (mode !== 'cloud') return;
    const root = document.documentElement;
    root.dataset.cloud = 'on';
    return () => { delete root.dataset.cloud; };
  }, [mode]);
  // cloud.page_layout: Cloud pages take the frame's width (styles/shell.css reads the mark)
  const frameLayout = mode === 'cloud' && on('cloud.page_layout');
  useEffect(() => {
    if (!frameLayout) return;
    const root = document.documentElement;
    root.dataset.pageLayout = 'frame';
    return () => { delete root.dataset.pageLayout; };
  }, [frameLayout]);

  const editing = route.page === 'edit';
  const here = destinationOf(route);
  // One manifest for both modes: in local mode every requirement is permissive, so this is the
  // same list as before; in Cloud the requirements decide (Workspace moves into More).
  const destinations = destinationsFor({ mode, feature: on });
  const primaryDestinations = destinations.filter((item) => item.id !== 'workspace');
  const workspace = destinations.find((item) => item.id === 'workspace');
  const cloudMore = mode === 'cloud' && more.length > 0;
  // The side bar lists the places themselves; the account's own pages sit in the account menu
  // without an account menu (no one to show) the account pages stay plain links, never unreachable
  // library.places: the Library's Add music is the way in to uploading, so the page keeps its
  // address but has no place of its own in the navigation (owner, 2026-11-30)
  const listed = on('library.places') ? more.filter((item) => item.id !== 'uploads') : more;
  const accountPlaces = account ? listed.filter((item) => ACCOUNT_PLACES.has(item.id)) : [];
  const railPlaces = account ? listed.filter((item) => !ACCOUNT_PLACES.has(item.id)) : listed;
  const classic = prefs.classicNav && on('app.classic_nav');
  // Cloud's side bar is grouped: the music, the party (Rooms and requests), then settings
  const cloudNav = cloudMore && !classic;
  const partyPlaces = railPlaces.filter((item) => item.id === 'rooms');
  const musicPlaces = railPlaces.filter((item) => item.id === 'uploads');
  const settingsPlaces = railPlaces.filter((item) => item.id !== 'rooms' && item.id !== 'uploads');
  const railPlace = (item: MoreDestination, group?: string) => (
    <li key={item.id} className="nav-place" data-group={group}>
      <PageLink to={item.path} data-tip={item.label} aria-label={item.label} aria-current={route.page === 'more' && route.id === item.id ? 'page' : undefined}>
        <Icon name={MORE_ICONS[item.id]} />
        <span className="nav-label">{item.label}</span>
      </PageLink>
    </li>
  );
  const requestsLabel = waitingRequests ? `Requests: Request a song, ${waitingRequests} waiting` : 'Requests: Request a song';
  const asked = useRise(waitingRequests);
  return (
    <div className={`shell ${stage ? 'on-stage' : ''} ${withPlayer ? 'with-player' : ''}`} data-mode={mode}>
      {!stage && <a className="skip-link" href="#content">Skip to the page</a>}
      {!stage && (
        <nav className="nav" aria-label="Main" data-rail-move={railMove ?? undefined}>
          <PageLink to="/mixes" className="brand" data-vt="brand-mark"><span className="brand-word">SelectaDJ</span><span className="visually-hidden">, go to Make a Mix</span><span className="brand-mark" aria-hidden="true">S</span></PageLink>
          <RailList>
            {cloudNav ? (
              <>
                {primaryDestinations.map((item, index) => (
                  <li key={item.id} data-group={index === 0 ? 'Music' : undefined}>
                    <PageLink to={item.path} data-tip={item.label} aria-label={item.label} aria-current={here === item.id && !editing ? 'page' : here === item.id ? 'true' : undefined}>
                      <Icon name={item.icon} />{bars && item.id === 'listen' && <PlayingBars />}
                      <span className="nav-label">{item.label}</span>
                    </PageLink>
                  </li>
                ))}
                {musicPlaces.map((item) => railPlace(item))}
                {hasMix && on('editor') && (
                  <li className="nav-context">
                    <PageLink to="/mix/current/edit" data-tip="Edit mix" aria-label="Edit mix" aria-current={editing ? 'page' : undefined}>
                      <Icon name="edit" />
                      <span className="nav-label">Edit mix</span>
                    </PageLink>
                  </li>
                )}
                {partyPlaces.map((item, index) => railPlace(item, index === 0 ? 'Party' : undefined))}
                {on('requests') && (
                  <li className="nav-place nav-request-item" data-group={partyPlaces.length ? undefined : 'Party'}>
                    <button className="nav-request" data-tip="Request a song" onClick={onRequests} aria-label={requestsLabel} title={on('app.shortcuts') ? 'Request a song (R)' : undefined}>
                      <Icon name="request" /><span className="nav-label">Request a song</span>{waitingRequests ? <span key={asked} className={asked ? 'count nav-badge feel-pop' : 'count nav-badge'}>{waitingRequests}</span> : null}
                    </button>
                  </li>
                )}
                {workspace && (
                  // On a phone Workspace is listed in More, so this item takes no slot in the tab bar
                  <li className="nav-more nav-more-cloud-workspace" data-group="Settings">
                    <PageLink className="nav-more-desktop" to={workspace.path} data-tip={workspace.label} aria-label={workspace.label} aria-current={here === workspace.id ? 'page' : undefined}>
                      <Icon name={workspace.icon} />
                      <span className="nav-label">{workspace.label}</span>
                    </PageLink>
                  </li>
                )}
                {settingsPlaces.map((item, index) => railPlace(item, !workspace && index === 0 ? 'Settings' : undefined))}
                <li className="nav-more nav-more-phone">
                  <button className="nav-more-mobile" aria-haspopup="dialog" aria-expanded={moreOpen} aria-current={route.page === 'more' || here === 'workspace' ? 'page' : undefined} aria-description={attention > 0 ? 'Workspace needs your attention' : undefined} onClick={() => setMoreOpen(true)}>
                    <Icon name="more" />
                    {attention > 0 && <span className="nav-attention" aria-hidden="true" />}
                    <span className="nav-label">More</span>
                  </button>
                </li>
              </>
            ) : (
              <>
              {classic
                ? classicDestinations().map((item) => (
                    <li key={item.path}>
                      <PageLink to={item.path} data-tip={item.label} aria-label={item.label} aria-current={(item.pages as string[]).includes(route.page) && !editing ? 'page' : undefined}>
                        <Icon name={item.icon} />
                        <span className="nav-label">{item.label}</span>
                      </PageLink>
                    </li>
                  ))
                : primaryDestinations.map((item) => (
                    <li key={item.id}>
                      <PageLink to={item.path} data-tip={item.label} aria-label={item.label} aria-current={here === item.id && !editing ? 'page' : here === item.id ? 'true' : undefined}>
                        <Icon name={item.icon} />{bars && item.id === 'listen' && <PlayingBars />}
                        <span className="nav-label">{item.label}</span>
                      </PageLink>
                    </li>
                  ))}
              {!classic && workspace && (
                // Browser-first Cloud (cloud.workspace) has its own More: on a phone Workspace is
                // listed there, so this item is the side bar's link only and takes no phone slot.
                <li className={cloudMore ? 'nav-more nav-more-cloud-workspace' : 'nav-more'}>
                  <PageLink className="nav-more-desktop" to={workspace.path} data-tip={workspace.label} aria-label={workspace.label} aria-current={here === workspace.id ? 'page' : undefined}>
                    <Icon name={workspace.icon} />
                    <span className="nav-label">{workspace.label}</span>
                  </PageLink>
                  {!cloudMore && <button className="nav-more-mobile" aria-haspopup="dialog" aria-expanded={moreOpen} aria-current={here === workspace.id ? 'page' : undefined} aria-description={attention > 0 ? 'Workspace needs your attention' : undefined} onClick={() => setMoreOpen(true)}>
                    <Icon name={workspace.icon} />
                    {attention > 0 && <span className="nav-attention" aria-hidden="true" />}
                    <span className="nav-label">More</span>
                  </button>}
                </li>
              )}
              {!classic && cloudMore && railPlaces.map((item) => (
                <li key={item.id} className="nav-place">
                  <PageLink to={item.path} data-tip={item.label} aria-label={item.label} aria-current={route.page === 'more' && route.id === item.id ? 'page' : undefined}>
                    <Icon name={MORE_ICONS[item.id]} />
                    <span className="nav-label">{item.label}</span>
                  </PageLink>
                </li>
              ))}
              {!classic && cloudMore && (
                <li className="nav-more nav-more-phone">
                  <button className="nav-more-mobile" aria-haspopup="dialog" aria-expanded={moreOpen} aria-current={route.page === 'more' ? 'page' : undefined} onClick={() => setMoreOpen(true)}>
                    <Icon name="more" />
                    <span className="nav-label">More</span>
                  </button>
                </li>
              )}
              {hasMix && on('editor') && (
                <li className="nav-context">
                  <PageLink to="/mix/current/edit" data-tip="Edit" aria-label="Edit" aria-current={editing ? 'page' : undefined}>
                    <Icon name="edit" />
                    <span className="nav-label">Edit</span>
                  </PageLink>
                </li>
              )}
              </>
            )}
          </RailList>
          <div className="nav-foot">
            {on('requests') && !cloudNav && (
              <button className="nav-request" onClick={onRequests} aria-label={requestsLabel} title={on('app.shortcuts') ? 'Request a song (R)' : 'Request a song'}>
                <Icon name="request" /><span className="nav-label">Request a song</span>{waitingRequests ? <span key={asked} className={asked ? 'count feel-pop' : 'count'}> {waitingRequests}</span> : ''}
              </button>
            )}
            {account && (
              <AccountMenu account={account} places={accountPlaces} current={route.page === 'more' ? route.id : null} />
            )}
            <button
              className="nav-collapse quiet"
              data-tip={collapsed ? 'Expand the side bar' : undefined}
              aria-pressed={collapsed}
              aria-label={collapsed ? 'Expand the side bar' : 'Collapse the side bar'}
              title={collapsed ? 'Expand the side bar' : 'Collapse the side bar'}
              onClick={() => {
                if (feelOn('motion')) setRailMove(collapsed ? 'opening' : 'closing');
                setPrefs({ railCollapsed: !collapsed });
              }}
            >
              <Icon name="rail" />
            </button>
          </div>
        </nav>
      )}
      <div className="content" id="content" tabIndex={-1} ref={content}>
        {!stage && <ContextBar route={route} onCommands={onCommands} onActivity={onActivity} onHelp={onHelp} onRequests={onRequests} waiting={waitingRequests} palette={prefs.palette} status={status} />}
        {/* Cloud: every notice sits in one stack on the page column, in the page's flow, so
            two at once never overlap each other or cover a control */}
        {mode === 'cloud' && banner ? <div className="shell-banners">{banner}</div> : banner}
        {children}
      </div>
      {dock.present && dockSong && <MiniPlayer player={player} now={now} song={dockSong} hasNext={hasNext ?? true} onRequests={onRequests} waiting={waitingRequests} cloud={mode === 'cloud'} closing={dock.closing} boxRef={dock.ref} note={playerNote} />}
      {moreOpen && cloudMore && (
        <Drawer title="More" onClose={() => setMoreOpen(false)}>
          <nav className="more-nav more-sheet" aria-label="More">
            <ul>
              {workspace && (
                <li className="more-nav-workspace">
                  <MoreRow to={workspace.path} icon={workspace.icon} label={workspace.label} about="Storage and connected music" current={here === workspace.id} onGo={() => setMoreOpen(false)} />
                </li>
              )}
              {listed.map((item) => (
                <li key={item.id}>
                  <MoreRow to={item.path} icon={MORE_ICONS[item.id]} label={item.label} about={MORE_LINES[item.id]} current={route.page === 'more' && route.id === item.id} onGo={() => setMoreOpen(false)} />
                </li>
              ))}
            </ul>
            {account && (
              <div className="more-account">
                <p><span className="account-avatar" aria-hidden="true">{account.email.slice(0, 1).toUpperCase()}</span><span className="account-who"><b title={account.email}>{account.email}</b><span>{account.plan} plan</span></span></p>
                {account.onStaffConsole && <button className="more-help" onClick={account.onStaffConsole}><Icon name="settings" /> Staff console</button>}
                <a className="more-help" href={supportHref('Help with SelectaDJ')}><Icon name="help" /> Help and support</a>
                <button className="more-signout" onClick={account.onSignOut}><Icon name="signout" /> Sign out</button>
              </div>
            )}
          </nav>
        </Drawer>
      )}
      {moreOpen && !cloudMore && (
        <Drawer title="More" onClose={() => setMoreOpen(false)}>
          <nav className="more-nav" aria-label="Workspace">
            <p className="eyebrow">Workspace</p>
            <p className="hint">{aboutOf('workspace')}.</p>
            <ul>
              {workspaceTabs().map((item) => (
                <li key={item.tab}>
                  <PageLink to={item.path} aria-current={route.page === 'workshop' && route.tab === item.tab ? 'page' : undefined} onClick={() => setMoreOpen(false)}>{item.label}</PageLink>
                </li>
              ))}
            </ul>
          </nav>
        </Drawer>
      )}
      <Toaster />
      <LiveRegion />
    </div>
  );
}

/** Who is signed in, for the side bar's account menu. */
/** onStaffConsole is set only for staff with the console flag on (CloudApp's showsAdmin). */
export type ShellAccount = { email: string; plan: string; onSignOut: () => void; onStaffConsole?: () => void };

const ACCOUNT_PLACES: ReadonlySet<string> = new Set(['account', 'billing']);
const MORE_ICONS: Record<MoreDestination['id'], IconName> = {
  account: 'user', billing: 'card', devices: 'system', rooms: 'users', workspace: 'settings', uploads: 'plus', listening_room: 'volume',
};

/** One line each for the phone's More sheet: short enough to stay on one line at 375 px. */
const MORE_LINES: Record<MoreDestination['id'], string> = {
  account: 'Sign-in, your data and settings',
  billing: 'Your plan, usage and payments',
  devices: 'Browsers signed in to play',
  rooms: 'Let guests ask for songs',
  workspace: 'Connected music and storage here',
  uploads: 'Upload songs to your library',
  listening_room: 'Judge transitions by ear',
};

/** A place in the phone's More sheet: its icon, its name and one line about it. The link is named by
 * the place alone; the line describes it. */
function MoreRow({ to, icon, label, about, current, onGo }: { to: string; icon: IconName; label: string; about: string; current: boolean; onGo: () => void }) {
  const aboutId = useId();
  return (
    <PageLink to={to} aria-label={label} aria-describedby={aboutId} aria-current={current ? 'page' : undefined} onClick={onGo}>
      <span className="more-icon" aria-hidden="true"><Icon name={icon} /></span>
      <span className="more-words"><b>{label}</b><span id={aboutId}>{about}</span></span>
      <span className="more-chevron" aria-hidden="true"><Icon name="up" size="toolbar" /></span>
    </PageLink>
  );
}

/** The foot of the Cloud side bar: who is signed in, their plan, their account pages and Sign out.
 * A menu button: Enter, Space or an arrow opens it with focus on an item; the arrows, Home and End
 * move through the items; Escape or a press outside closes it and gives focus back to the button. */
function AccountMenu({ account, places, current }: { account: ShellAccount; places: readonly MoreDestination[]; current: string | null }) {
  const [open, setOpen] = useState(false);
  const holder = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const start = useRef<'first' | 'last'>('first');
  const menuId = useId();
  const items = () => [...(menu.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])];
  const close = (returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) opener.current?.focus();
  };
  useEffect(() => {
    if (!open) return;
    const all = items();
    (start.current === 'last' ? all[all.length - 1] : all[0])?.focus();
    const away = (event: MouseEvent) => { if (!holder.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', away);
    return () => document.removeEventListener('mousedown', away);
  }, [open]);
  const keys = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!open) {
      if (event.target === opener.current && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
        event.preventDefault();
        start.current = event.key === 'ArrowUp' ? 'last' : 'first';
        setOpen(true);
      }
      return;
    }
    if (event.key === 'Escape') {
      event.stopPropagation();
      close(true);
      return;
    }
    if (event.key === 'Tab') {
      setOpen(false);
      return;
    }
    const all = items();
    const at = all.indexOf(document.activeElement as HTMLElement);
    const to = event.key === 'ArrowDown' ? (at + 1) % all.length
      : event.key === 'ArrowUp' ? (at - 1 + all.length) % all.length
      : event.key === 'Home' ? 0
      : event.key === 'End' ? all.length - 1
      : -1;
    if (to < 0) return;
    event.preventDefault();
    all[to]?.focus();
  };
  const onPlace = current !== null && places.some((item) => item.id === current);
  return (
    <div className="nav-account" ref={holder} onKeyDown={keys}>
      <button ref={opener} className="nav-account-button" aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined} data-tip="Account" data-current={onPlace ? 'true' : undefined} onClick={() => { start.current = 'first'; setOpen(!open); }}>
        <span className="account-avatar" aria-hidden="true">{account.email.slice(0, 1).toUpperCase()}</span>
        {/* named by its words, so the name says what is seen (WCAG 2.5.3): "Account: email, Free plan" */}
        <span className="account-who nav-label"><span className="visually-hidden">Account:</span>{' '}<b>{account.email}</b><span className="visually-hidden">,</span>{' '}<span>{account.plan} plan</span></span>
        <span className="nav-label account-caret" aria-hidden="true"><Icon name="up" size="toolbar" /></span>
      </button>
      {open && (
        <div ref={menu} id={menuId} className="nav-account-menu" role="menu" aria-label="Account" data-motion="pop">
          <p className="nav-account-id" role="presentation"><b title={account.email}>{account.email}</b><span>{account.plan} plan</span></p>
          {places.map((item) => (
            <PageLink key={item.id} role="menuitem" tabIndex={-1} to={item.path} aria-current={current === item.id ? 'page' : undefined} onClick={() => close(false)}>
              <Icon name={MORE_ICONS[item.id]} size="toolbar" /> {item.label}
            </PageLink>
          ))}
          {account.onStaffConsole && <button role="menuitem" tabIndex={-1} onClick={() => { close(true); account.onStaffConsole?.(); }}><Icon name="settings" size="toolbar" /> Staff console</button>}
          <a role="menuitem" tabIndex={-1} href={supportHref('Help with SelectaDJ')} onClick={() => close(false)}><Icon name="help" size="toolbar" /> Help and support</a>
          <button role="menuitem" tabIndex={-1} className="nav-account-signout" onClick={() => { close(true); account.onSignOut(); }}><Icon name="signout" size="toolbar" /> Sign out</button>
        </div>
      )}
    </div>
  );
}
