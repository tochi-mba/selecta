import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { LucyView } from '../lucy/reducer';

// Where Lucy's chat scrolls to, so nobody has to chase her answer (owner, 2026-12-01: "they
// shouldn't have to keep scrolling just to be able to see what they need to see").
//
// The pattern the leading chats share (ChatGPT, Codex, the shadcn and Nuxt chat lists):
// - Sending puts your message at the top with a little of the turn before above it, and Lucy's
//   steps, card and answer fill the space under it. A spacer after the last turn makes room, so a
//   short reply can sit under your message too.
// - While you are following, the newest part of the turn (a step, the card asking you to decide,
//   the answer) is kept in view: enough to show its end, never past its start, so a long answer
//   is read from the top and never chased to its tail.
// - Scrolling, a wheel, a swipe or a scroll key of yours stops all of that, and new parts are
//   counted on a "New messages" button instead; reaching the end again, the button or a new send
//   starts following again. Selecting text holds the view still too. While a finger is down, and
//   while the swipe it started is still coasting, nothing is ever scrolled for you.
// - Reading above, your place holds while a part higher up changes height: the browser's own
//   scroll anchoring does that, and where it has none (Safari before 27) the hook notes a visible
//   part's top and scrolls by however far it moved (`anchors`).
// - A conversation that opens finished stays where the page put it (LX, 2026-11-12: it opens at
//   its top); `openAt: 'latest'` (the narrow drawer) opens at the last exchange instead.
//
// Every move is instant: a smooth scroll would fight the next correction, and reduced motion
// wants none anyway.

/** How much of the turn before stays above your message once it moves to the top. */
export const PEEK_PX = 56;
/** Within this of the end counts as being at the end. */
export const END_PX = 48;
/** A scroll this soon after your wheel, touch, key or scrollbar press is yours. */
const INTENT_MS = 350;
/** While a swipe coasts, each scroll it makes keeps it yours for this much longer. */
const COAST_MS = 140;
/** A finger that never reports lifting (its element went away) stops counting after this. */
const TOUCH_STALE_MS = 3000;
/** A send whose message never shows up stops waiting for it. */
const PIN_WAIT_MS = 10_000;

type Mode = 'following' | 'reading';

/** Whether the browser holds a reader's place itself while content above changes height
 * (`overflow-anchor`). Safari and iOS Safari have it only from 27, so before that the hook
 * holds the place (as use-stick-to-bottom does). */
export function anchors(): boolean {
  return typeof CSS !== 'undefined' && typeof CSS.supports === 'function' && CSS.supports('overflow-anchor: auto');
}

/** The first part whose bottom shows below the view's top: the one a reader's place hangs on. */
function anchorOf(root: HTMLElement, view: { top: number }): { node: HTMLElement; top: number } | null {
  for (const node of itemsOf(root)) {
    const rect = node.getBoundingClientRect();
    if (rect.bottom > view.top) return { node, top: rect.top };
  }
  return null;
}

/** A key that changes whenever the transcript's parts or their states do. */
export function contentKeyOf(view: LucyView, pending: string | undefined): string {
  const last = view.messages[view.messages.length - 1];
  const settled = Object.values(view.cards).filter((card) => card.status !== 'queued' && card.status !== 'running').length;
  return `${view.messages.length}:${last?.content.length ?? 0}:${last?.status}:${view.notes.length}:${view.planOrder.length}:${settled}:${pending}:${view.permissions.length}:${view.actions.map((action) => action.status).join(',')}`;
}

const SCROLL_KEYS = new Set(['PageUp', 'PageDown', 'Home', 'End', 'ArrowUp', 'ArrowDown', ' ']);

/** The transcript's parts in order: each entry of the log, then what is drawn after it (a
 * question waiting for your answer), never the spacer or "Show earlier messages". */
function itemsOf(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(':scope .lucy-log > li, :scope > :not([role="log"], .lucy-log-spacer, .lucy-older)'));
}

/** The newest part of the transcript, and the last message you sent. */
function partsOf(root: HTMLElement): { newest: HTMLElement | null; sent: HTMLElement | null; sentCount: number; count: number } {
  const items = itemsOf(root);
  const sentAll = items.filter((one) => one.classList.contains('is-user'));
  return { newest: items[items.length - 1] ?? null, sent: sentAll[sentAll.length - 1] ?? null, sentCount: sentAll.length, count: items.length };
}

/** What the person can see of the scroller, in viewport coordinates. With the window scrolling,
 * a sticky composer (`.lucy-dock`) covers the bottom and the page's scroll-padding the top. */
function viewOf(scroller: HTMLElement | null): { top: number; bottom: number } {
  if (scroller) {
    const rect = scroller.getBoundingClientRect();
    // Never taller than the screen: a box that has grown to hold everything (its spacer counted
    // in its own height) would otherwise ask for a spacer as tall as itself, again and again.
    const height = window.visualViewport?.height ?? window.innerHeight;
    return {
      top: Math.max(0, rect.top + scroller.clientTop),
      bottom: Math.min(height > 0 ? height : Infinity, rect.top + scroller.clientTop + scroller.clientHeight),
    };
  }
  const padding = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  const height = window.visualViewport?.height ?? window.innerHeight;
  const dock = document.querySelector<HTMLElement>('.lucy-dock');
  const dockTop = dock && getComputedStyle(dock).position === 'sticky' ? dock.getBoundingClientRect().top : Infinity;
  return { top: padding, bottom: Math.min(height, dockTop) };
}

function atEnd(scroller: HTMLElement | null): boolean {
  if (scroller) return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight <= END_PX;
  return document.documentElement.scrollHeight - window.scrollY - window.innerHeight <= END_PX;
}

function scrollByPx(scroller: HTMLElement | null, by: number): void {
  if (Math.abs(by) < 1) return;
  if (scroller) scroller.scrollTop += by;
  else window.scrollBy({ top: by, behavior: 'instant' as ScrollBehavior });
}

/** Text the person is selecting inside the log: the view holds still while they do. */
function selecting(log: HTMLElement): boolean {
  const selection = typeof document.getSelection === 'function' ? document.getSelection() : null;
  return !!selection && !selection.isCollapsed && !!selection.anchorNode && log.contains(selection.anchorNode);
}

/** How far to scroll so `block` shows: enough to see its end, never past its start (which stays
 * `peek` under the top). Negative never: following only moves down. */
export function followBy(block: { top: number; bottom: number }, view: { top: number; bottom: number }, peek = PEEK_PX): number {
  const toEnd = block.bottom - view.bottom;
  const toStart = block.top - view.top - peek;
  return Math.max(0, Math.min(toEnd, toStart));
}

/** How tall the spacer after the last turn must be for your message to reach the top: the view's
 * height, less the peek, less what the turn already fills below the message's top. */
export function spacerFor(sentTop: number, contentBottom: number, view: { top: number; bottom: number }, peek = PEEK_PX): number {
  return Math.max(0, Math.round(view.bottom - view.top - peek - (contentBottom - sentTop)));
}

export function useChatScroll({ scroller, log, contentKey, active, scope, openAt = 'page', ongoing = false, loaded = true }: {
  /** The element that scrolls, or null when the window does (the full Lucy page). */
  scroller: () => HTMLElement | null;
  /** The transcript's own element (`Transcript`'s `rootRef`). */
  log: () => HTMLElement | null;
  /** Changes whenever the transcript does. */
  contentKey: string;
  /** The chat is on screen (a tab may hide it). */
  active: boolean;
  /** The conversation shown: a new one resets everything. */
  scope: string | null;
  /** 'page': a conversation opens where the page puts it. 'latest': at its last exchange. */
  openAt?: 'page' | 'latest';
  /** Still going when it opened: follow it from the start. */
  ongoing?: boolean;
  /** The conversation's own messages are in (`LucyView.loaded`). Nothing is counted as new until
   * they are, so a conversation that opens finished never offers its whole self as new messages. */
  loaded?: boolean;
}) {
  const mode = useRef<Mode>(ongoing ? 'following' : 'reading');
  const intentUntil = useRef(0);
  /** A finger is down, or the swipe it started is still coasting, until this time. */
  const touchUntil = useRef(0);
  const touching = useRef(false);
  const holdTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const pin = useRef<{ count: number; until: number } | null>(null);
  const sentThisScope = useRef(false);
  const lastSent = useRef(0);
  const spacer = useRef<HTMLElement | null>(null);
  /** Parts already counted; -1 until a newly opened conversation has been looked at once. */
  const seen = useRef(-1);
  const [fresh, setFresh] = useState(0);
  const opened = useRef<string | null | undefined>(undefined);
  /** Where the part a reader's place hangs on was, for a browser that cannot hold it itself. */
  const place = useRef<{ node: HTMLElement; top: number } | null>(null);
  const noteRef = useRef<() => void>(() => {});
  const ongoingNow = useRef(ongoing);
  ongoingNow.current = ongoing;

  const setSpacer = (height: number) => {
    const node = spacer.current;
    if (node && node.style.height !== `${height}px`) node.style.height = `${height}px`;
  };

  /** One look at the layout: grow or shrink the spacer, then pin or follow. */
  const settle = useCallback((force = false) => {
    const list = log();
    if (!list || !active) return;
    const box = scroller();
    const held = place.current;
    if (held && mode.current === 'reading' && !force && held.node.isConnected && Date.now() >= touchUntil.current) {
      // a part above changed height while you read: put your place back where it was
      scrollByPx(box, held.node.getBoundingClientRect().top - held.top);
    }
    const view = viewOf(box);
    const { newest, sent, sentCount } = partsOf(list);
    if (sent && newest && sentThisScope.current) {
      setSpacer(spacerFor(sent.getBoundingClientRect().top, newest.getBoundingClientRect().bottom, view));
    } else {
      setSpacer(0);
    }
    const waiting = pin.current;
    if (waiting && Date.now() > waiting.until) pin.current = null;
    if (pin.current && sent && sentCount > pin.current.count && Date.now() >= touchUntil.current) {
      // your message is here: to the top, with a peek of what came before
      pin.current = null;
      mode.current = 'following';
      scrollByPx(box, sent.getBoundingClientRect().top - view.top - PEEK_PX);
      return;
    }
    if (!newest || (mode.current !== 'following' && !force) || selecting(list)) return;
    // never move the view under a finger, or while its swipe is still coasting: catch up after
    if (Date.now() < touchUntil.current) {
      clearTimeout(holdTimer.current);
      holdTimer.current = setTimeout(() => settleRef.current(), COAST_MS + 20);
      return;
    }
    scrollByPx(box, followBy(newest.getBoundingClientRect(), view));
  }, [active, log, scroller]);
  /** Note where your place is now, where the browser will not hold it (`anchors`). */
  const note = useCallback(() => {
    const list = log();
    place.current = list && !anchors() ? anchorOf(list, viewOf(scroller())) : null;
  }, [log, scroller]);
  noteRef.current = note;
  const settleRef = useRef<(force?: boolean) => void>(() => {});
  settleRef.current = settle;

  // a new conversation: nothing carried over; it opens where the page or the drawer wants it
  useLayoutEffect(() => {
    if (opened.current === scope) return;
    const created = opened.current !== undefined && Date.now() - lastSent.current < PIN_WAIT_MS;
    opened.current = scope;
    // the conversation your send just made is still that conversation: keep following it
    if (created) return;
    pin.current = null;
    sentThisScope.current = false;
    setFresh(0);
    seen.current = -1;
    mode.current = ongoingNow.current ? 'following' : 'reading';
    if (openAt !== 'latest') return;
    const frame = requestAnimationFrame(() => {
      const list = log();
      const box = scroller();
      if (!list || !box) return;
      const { sent } = partsOf(list);
      // the last exchange from its start: what you asked, then what Lucy did
      box.scrollTop = sent ? box.scrollTop + sent.getBoundingClientRect().top - viewOf(box).top - PEEK_PX : box.scrollHeight;
      mode.current = 'following';
    });
    return () => cancelAnimationFrame(frame);
  }, [scope, openAt, log, scroller]);

  // the transcript changed: settle, and count what arrived out of sight
  useLayoutEffect(() => { settle(); note(); }, [contentKey, settle, note]);
  useEffect(() => {
    // what a conversation already held when it opened is never new: while it is not in (opening,
    // or switching to another) nothing is counted, and the count starts again once it is
    if (!loaded) {
      seen.current = -1;
      return;
    }
    const list = log();
    const count = list ? partsOf(list).count : 0;
    const added = seen.current < 0 ? 0 : count - seen.current;
    seen.current = count;
    if (added > 0 && mode.current === 'reading') setFresh((was) => was + added);
    if (added < 0) setFresh(0);
  }, [contentKey, log, scope, loaded]);

  // anything that changes size (a step opening, the card arriving, the window, the keyboard)
  useEffect(() => {
    if (!active || typeof ResizeObserver === 'undefined') return;
    let frame = 0;
    const later = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(() => { settle(); note(); }); };
    const watch = new ResizeObserver(later);
    const list = log();
    if (list) watch.observe(list);
    const box = scroller();
    if (box) watch.observe(box);
    window.visualViewport?.addEventListener('resize', later);
    window.addEventListener('resize', later);
    return () => {
      cancelAnimationFrame(frame);
      watch.disconnect();
      window.visualViewport?.removeEventListener('resize', later);
      window.removeEventListener('resize', later);
    };
  }, [active, log, scroller, settle, note, scope]);

  // your own scrolling decides: away from the end you are reading, at the end you follow again
  useEffect(() => {
    const box = scroller();
    const target: HTMLElement | Window = box ?? window;
    const yours = () => { intentUntil.current = Date.now() + INTENT_MS; };
    const key = (event: KeyboardEvent) => {
      const typing = event.target instanceof HTMLElement && event.target.closest('textarea, input, [contenteditable="true"]');
      if (!typing && SCROLL_KEYS.has(event.key)) yours();
    };
    const press = (event: PointerEvent) => { if (box && event.target === box) yours(); };
    // a finger: yours from the first touch, through the swipe, and while it coasts after letting go
    const drag = () => { touching.current = true; touchUntil.current = Date.now() + TOUCH_STALE_MS; yours(); };
    const up = () => {
      if (!touching.current) return;
      touching.current = false;
      touchUntil.current = Date.now() + INTENT_MS;
      yours();
    };
    const scrolled = () => {
      noteRef.current();
      const now = Date.now();
      const touched = now < touchUntil.current;
      if (now > intentUntil.current && !touched) return; // ours, or the browser's own anchoring
      if (touched && touching.current) {
        touchUntil.current = now + TOUCH_STALE_MS;
      } else if (touched) {
        // coasting: each scroll it makes keeps it yours a little longer
        touchUntil.current = Math.max(touchUntil.current, now + COAST_MS);
        intentUntil.current = Math.max(intentUntil.current, now + COAST_MS);
      }
      pin.current = null;
      if (atEnd(box)) {
        mode.current = 'following';
        setFresh(0);
      } else {
        mode.current = 'reading';
      }
    };
    target.addEventListener('wheel', yours, { passive: true });
    target.addEventListener('touchstart', drag, { passive: true });
    target.addEventListener('touchmove', drag, { passive: true });
    window.addEventListener('touchend', up, { passive: true });
    window.addEventListener('touchcancel', up, { passive: true });
    target.addEventListener('scroll', scrolled, { passive: true });
    window.addEventListener('keydown', key);
    box?.addEventListener('pointerdown', press);
    return () => {
      target.removeEventListener('wheel', yours);
      target.removeEventListener('touchstart', drag);
      target.removeEventListener('touchmove', drag);
      window.removeEventListener('touchend', up);
      window.removeEventListener('touchcancel', up);
      target.removeEventListener('scroll', scrolled);
      window.removeEventListener('keydown', key);
      box?.removeEventListener('pointerdown', press);
    };
  }, [scroller, active]);
  useEffect(() => () => clearTimeout(holdTimer.current), []);

  /** You sent something: follow again, and put your message at the top once it shows. */
  const sent = useCallback(() => {
    const list = log();
    sentThisScope.current = true;
    lastSent.current = Date.now();
    mode.current = 'following';
    setFresh(0);
    pin.current = { count: list ? partsOf(list).sentCount : 0, until: Date.now() + PIN_WAIT_MS };
  }, [log]);

  /** The "New messages" button: follow again, showing the newest part (from its start when it
   * is taller than the view). */
  const jump = useCallback(() => {
    mode.current = 'following';
    setFresh(0);
    settle(true);
  }, [settle]);

  /** The spacer after the transcript (`Transcript`'s `scrollTail`). */
  const spacerRef = useCallback((node: HTMLElement | null) => { spacer.current = node; }, []);

  /** Whether a send of yours is still settling, so the page leaves the scrolling to this. */
  const recentlySent = useCallback(() => Date.now() - lastSent.current < PIN_WAIT_MS, []);

  return { fresh, jump, sent, spacerRef, recentlySent };
}
