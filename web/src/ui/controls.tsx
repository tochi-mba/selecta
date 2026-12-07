import { errorText } from '../errors';
import { ButtonHTMLAttributes, cloneElement, Component, ErrorInfo, HTMLAttributes, KeyboardEvent, ReactElement, ReactNode, RefObject, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { returnFocus } from './focusReturn';
import { createPortal } from 'react-dom';
import { showProblem } from './toasts';
import { Icon, IconName } from './Icon';
import { exitGhost, usePresence } from './exitMotion';
import { newReference, reportProblem, supportHref } from '../support';
import { isChunkLoadError, StaleBuildPanel } from './staleBuild';
import { feelOn } from '../feel/root';
import { INDICATOR_CLASS } from '../feel/indicator';
import { growFrom, staggerIn, useListHighlight } from './primitives';
import { dragToClose } from './sheetDrag';
import { tick } from '../feel/haptics';
export { Skeleton } from './Skeleton';

/** How long the drawn tick shows after an Action finishes, before its label comes back (ADR-0477). */
const DONE_MS = 900;
/** How long an Action waits before it stops looking busy and offers another go. Generous on
 * purpose: it is for a promise that will never settle, not for slow work. */
export const ACTION_LIMIT_MS = 60_000;
export const TOO_LONG = 'That is taking too long to answer. Try again, or check back in a moment.';

/** A button that does something that takes time. It shows it's working from the moment it's pressed
 * until that exact thing has finished, can't be pressed twice meanwhile, and says if it went wrong.
 * `waiting` is for when a neighbour's action has to finish first: unlike `disabled`, it leaves the
 * button in the tab order, so whoever pressed it isn't thrown back to the top of the page.
 *
 * With data-feel~='motion' (ADR-0477) the end is shown as well as the start: when the work really
 * finished, a tick is drawn over the label for about 900ms (the label keeps its room, so nothing
 * moves, and its words stay the button's name); when it failed, the edge turns the danger colour
 * once, with no shake. Without it, exactly the behaviour above and nothing more.
 *
 * Work that catches and reports its own trouble resolves the literal `false` to say "this did not
 * succeed": no tick is drawn and no second message is shown, only the danger edge. */
export function Action({
  run,
  working,
  failed,
  waiting,
  busy: workingElsewhere,
  limit = ACTION_LIMIT_MS,
  tick = true,
  children,
  ...rest
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'> & {
  run: () => Promise<unknown> | unknown;
  /** Words only. While idle they are drawn by CSS from data-label to hold their room, so no busy
   * words sit in the page while nothing is busy; a node would have to stay in the page, hidden. */
  working?: string;
  failed?: string;
  waiting?: boolean;
  /** Its work is going on somewhere else, such as a confirmation it opened (MI-0138-08). */
  busy?: boolean;
  /** How long, in ms, before a press that has not finished frees the button and says it took too
   * long. 0 (or Infinity) for work that is legitimately long, such as an export or an analysis. */
  limit?: number;
  /** false when the control shows its own success, as CopyButton's mark turns into a tick */
  tick?: boolean;
}) {
  const [pressed, setBusy] = useState(false);
  const [ending, setEnding] = useState<'done' | 'failed' | null>(null);
  const busy = pressed || !!workingElsewhere;
  const going = useRef(false);
  const mounted = useRef(true);
  const endTimer = useRef(0);
  const attempts = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      window.clearTimeout(endTimer.current);
    };
  }, []);
  const end = (how: 'done' | 'failed') => {
    if (!mounted.current || !feelOn('motion')) return;
    window.clearTimeout(endTimer.current);
    setEnding(how);
    endTimer.current = window.setTimeout(() => {
      if (mounted.current) setEnding(null);
    }, DONE_MS);
  };
  const press = async () => {
    if (going.current || waiting || workingElsewhere) return;
    going.current = true;
    const attempt = ++attempts.current;
    window.clearTimeout(endTimer.current);
    setEnding(null);
    setBusy(true);
    // A promise that never settles (a swallowed browser prompt, a request the network dropped)
    // must not hold the button for ever: after the limit the button comes back and says so. The
    // work itself is not cancelled, so a late result still lands wherever `run` puts it.
    let gaveUp = false;
    const giveUp = limit > 0 && Number.isFinite(limit) ? window.setTimeout(() => {
      if (attempts.current !== attempt) return;
      gaveUp = true;
      going.current = false;
      if (mounted.current) setBusy(false);
      showProblem(TOO_LONG);
      end('failed');
    }, limit) : 0;
    let how: 'done' | 'failed' = 'done';
    try {
      if ((await run()) === false) how = 'failed';
    } catch (error) {
      how = 'failed';
      showProblem(failed ?? (errorText(error) || 'That didn’t work. Try again.'));
    } finally {
      window.clearTimeout(giveUp);
      if (!gaveUp) {
        going.current = false;
        if (mounted.current) setBusy(false);
      }
    }
    if (!gaveUp) end(how);
  };
  const done = tick && ending === 'done' && !busy;
  // Both labels keep one slot so the width never changes, but only the one that is true is text:
  // a words-only label that is not true is drawn by CSS from `data-label` (with empty alternative
  // text), so no accessible name or page text ever carries "Saving…" while nothing is saving. The
  // busy label is always words; the idle label may hold an icon, and stays hidden while busy.
  const idle = (text: ReactNode, shown: boolean) => (shown ? text : typeof text === 'string' ? '' : text);
  const reserve = (text: ReactNode, shown: boolean) => (!shown && typeof text === 'string' ? text : undefined);
  const labels = working ? <span className="action-labels"><span aria-hidden={busy || undefined} data-label={reserve(children, !busy)} style={{ visibility: busy ? 'hidden' : undefined }}>{idle(children, !busy)}</span><span aria-hidden={!busy || undefined} data-label={reserve(working, busy)} style={{ visibility: busy ? undefined : 'hidden' }}>{idle(working, busy)}</span></span> : children;
  return (
    <button {...rest} aria-disabled={busy || waiting || rest.disabled || undefined} aria-busy={busy || undefined} data-working={busy || undefined} data-done={done || undefined} data-failed={(ending === 'failed' && !busy) || undefined} onClick={() => void press()}>
      {done ? <span className="action-done"><span className="action-done-label">{labels}</span><svg className="action-tick" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path pathLength={1} d="M5 12.5l4.5 4.5L19 7.5" /></svg></span> : labels}
    </button>
  );
}

export type StatusKind = 'planned' | 'queued' | 'working' | 'paused' | 'recovering' | 'ready' | 'warning' | 'blocked' | 'failed' | 'needs-action' | 'unavailable';

const STATUS: Record<StatusKind, { words: string; mark: IconName }> = {
  planned: { words: 'Planned', mark: 'circle' },
  queued: { words: 'In line', mark: 'clock' },
  working: { words: 'Working on it', mark: 'half' },
  // MP-0293-05: stopped on purpose, so it reads apart from waiting in line or never started
  paused: { words: 'Paused', mark: 'pause' },
  recovering: { words: 'Recovering', mark: 'half' },
  ready: { words: 'Ready', mark: 'check' },
  warning: { words: 'Ready, with a warning', mark: 'warning' },
  blocked: { words: 'Blocked', mark: 'warning' },
  failed: { words: 'Didn’t work', mark: 'close' },
  'needs-action': { words: 'Needs you', mark: 'dot' },
  unavailable: { words: 'Not available', mark: 'minus' },
};

/** The same words and the same marks everywhere, so a state never relies on colour alone. */
export function Status({ kind, children, title }: { kind: StatusKind; children?: ReactNode; title?: string }) {
  return (
    <span className={`status status-${kind}`} title={title}>
      <Icon name={STATUS[kind].mark} size="compact" />
      {children ?? STATUS[kind].words}
    </span>
  );
}

/** Something couldn't be loaded. That's not the same as there being nothing, so it never looks like it. */
export function Problem({ children, retry }: { children: ReactNode; retry?: () => Promise<unknown> | unknown }) {
  return (
    <div className="problem" role="alert">
      <p>{children}</p>
      {retry && <Action run={retry} working="Trying again…">Try again</Action>}
    </div>
  );
}

/** A page that stopped drawing: its own frame says so and the rest of the app (the player above it
 * included) keeps going. It offers Try again, Reload and Contact support with a short reference,
 * and never shows the error itself. A page file a deploy removed shows the updated panel instead.
 * `whole` is the outermost frame, around the entire app, for a crash with nothing above it. */
export class Section extends Component<{ name: string; children: ReactNode; whole?: boolean }, { failed: boolean; reference: string; stale: boolean }> {
  state = { failed: false, reference: '', stale: false };

  static getDerivedStateFromError(error: unknown) {
    return { failed: true, reference: newReference(), stale: isChunkLoadError(error) };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // the reference goes to the console with the error, so a support copy can be matched to it
    console.error(`${this.props.name} stopped working (reference ${this.state.reference})`, error, info.componentStack);
    reportProblem(this.state.reference, isChunkLoadError(error) ? 'stale_build' : 'page_crash');
  }

  render() {
    if (!this.state.failed) return this.props.children;
    if (this.state.stale) return <StaleBuildPanel />;
    const { name, whole } = this.props;
    const reference = this.state.reference;
    return (
      <main className="page section-failed" id="main">
        <h1 className="display small">{whole ? 'SelectaDJ stopped working.' : `${name} stopped working.`}</h1>
        <p className="lede" role="alert">{whole
          ? 'Your music, mixes and account are safe. Try again, or reload the page.'
          : 'Your music, mixes and anything playing are fine. This page just needs to start again.'}</p>
        <div className="section-failed-actions">
          <button type="button" className="primary" onClick={() => this.setState({ failed: false })}>Try again</button>
          <button type="button" onClick={() => window.location.reload()}>Reload</button>
          <a className="button quiet" href={supportHref(`${whole ? 'SelectaDJ' : name} stopped working`, reference)}>Contact support</a>
        </div>
        <p className="hint">If you contact support, quote reference <code>{reference}</code>.</p>
      </main>
    );
  }
}

/** The control a dialog grows out of (ADR-0477): the last thing pressed, remembered for a moment by
 * one listener on the whole page. A keyboard press fires click too, so it counts. Only with the
 * feel's motion on; otherwise nothing is measured. */
let lastPress: { rect: DOMRect; at: number } | null = null;
const PRESS_FRESH_MS = 1000;
function rememberPress(event: Event) {
  if (!feelOn('motion')) return;
  const control = event.target instanceof Element ? event.target.closest('button, a, summary, [role="button"], [role^="menuitem"]') : null;
  if (control) lastPress = { rect: control.getBoundingClientRect(), at: Date.now() };
}
if (typeof document !== 'undefined') document.addEventListener('click', rememberPress, true);

/** A check, radio or switch taken by hand gives a phone's small tick (feel/haptics, which does
 * nothing where it cannot buzz or the person turned it off). One listener for the whole page, on
 * the change the person made, so a box set by the page itself never buzzes. */
function tickOnChoice(event: Event) {
  const input = event.target;
  if (input instanceof HTMLInputElement && (input.type === 'checkbox' || input.type === 'radio')) tick();
}
if (typeof document !== 'undefined') document.addEventListener('change', tickOnChoice, true);

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])';
let openOverlays = 0;
let previousOverflow = '';
const overlayStack: HTMLElement[] = [];

const chromeInert = new Set<Element>();
const KEPT_CHROME = '.nav, .mini';
/** Only the top overlay can be reached. Everything underneath it is inert: the page, and any overlay
 * this one opened on top of. A sheet that keeps the shell's chrome (SF-0203-06) leaves the tab bar and
 * the mini-player live: everything else in the page goes inert, one branch at a time. */
function syncInert() {
  const top = overlayStack[overlayStack.length - 1];
  const root = document.getElementById('root');
  for (const node of chromeInert) node.removeAttribute('inert');
  chromeInert.clear();
  const kept = top?.dataset.keepsChrome === 'true' && root ? [...root.querySelectorAll(KEPT_CHROME)] : [];
  if (top && kept.length && root) {
    root.removeAttribute('inert');
    const path = new Set<Element>();
    for (const node of kept) for (let at: Element | null = node; at && at !== root; at = at.parentElement) path.add(at);
    for (const branch of path) {
      if (kept.includes(branch)) continue;
      for (const sibling of branch.children) {
        if (path.has(sibling) || sibling.hasAttribute('inert')) continue;
        sibling.setAttribute('inert', '');
        chromeInert.add(sibling);
      }
    }
    for (const child of root.children) {
      if (path.has(child) || child.hasAttribute('inert')) continue;
      child.setAttribute('inert', '');
      chromeInert.add(child);
    }
  } else if (top) root?.setAttribute('inert', '');
  else root?.removeAttribute('inert');
  for (const item of overlayStack) {
    if (item === top) item.removeAttribute('inert');
    else item.setAttribute('inert', '');
  }
}

/** The tab loop must use what the browser can actually focus, not hidden disclosure content,
 * CSS-hidden actions or fields belonging to an inert subpanel. */
function canFocusInOverlay(node: HTMLElement, panel: HTMLElement | null): boolean {
  if (node.matches('input[type="hidden"]') || node.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
  const collapsed = node.closest('details:not([open])');
  if (collapsed && !collapsed.querySelector('summary')?.contains(node)) return false;
  for (let part: HTMLElement | null = node; part && part !== panel; part = part.parentElement) {
    const style = getComputedStyle(part);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
  }
  return true;
}

/** Anything that sits on top of the page: focus goes in, stays in, and returns where it was, or to the
 * start of the page if what it came from has gone. */
function Overlay({
  title,
  onClose,
  kind,
  children,
  footer,
  keepsChrome,
  className,
  role = 'dialog',
  describedBy,
  grabber,
}: {
  title: string;
  onClose: () => void;
  kind: 'dialog' | 'sheet' | 'drawer' | 'workspace';
  children: ReactNode;
  footer?: ReactNode;
  /** stops above the tab bar and mini-player and leaves them working, for a side task beside the music */
  keepsChrome?: boolean;
  /** an extra class on the overlay's root, such as `confirm-dialog` */
  className?: string;
  /** `alertdialog` for a question that interrupts, such as a confirmation */
  role?: 'dialog' | 'alertdialog';
  /** the id of the text that explains the dialog, read with its title */
  describedBy?: string;
  /** a sheet's grabber, drawn above its title (the editor's resizable sheets) */
  grabber?: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const holder = useRef<HTMLDivElement>(null);
  const titleId = useId();
  // ADR-0477: on a phone a drawer or sheet can be dragged down by its title bar to close it. A sheet
  // that brings its own grabber (the editor's PhoneSheet) handles its own drag, so it is left alone.
  const closeNow = useRef(onClose);
  closeNow.current = onClose;
  useEffect(() => {
    if ((kind !== 'sheet' && kind !== 'drawer') || grabber || !panel.current) return undefined;
    return dragToClose(panel.current, () => closeNow.current());
  }, [kind, !grabber]);
  // A layout effect, so its clean-up runs while the overlay is still in the page (EX-0131-02). With a
  // passive effect React removed the panel first: focus fell to the body for a moment while the app was
  // made reachable again, and NVDA read the side rail at the top of the page before the opener.
  useLayoutEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    // A list can re-render while the overlay is open and replace the button that opened it.
    // `data-focus-key` names that button stably, so focus goes back to its replacement.
    const beforeKey = before?.dataset.focusKey;
    const beforeScroll = { x: window.scrollX, y: window.scrollY, url: window.location.href };
    if (openOverlays++ === 0) {
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
    }
    const mine = holder.current;
    if (mine) overlayStack.push(mine);
    syncInert();
    const first = [...(panel.current?.querySelectorAll<HTMLElement>('[data-autofocus]') ?? [])]
      .find((node) => canFocusInOverlay(node, panel.current)) ?? panel.current;
    first?.focus();
    // With the feel on, a dialog grows out of the control that opened it: the one just pressed, or
    // the one that had focus; with neither, from its own centre (the stylesheet's default).
    if (kind === 'dialog') {
      const pressed = lastPress && Date.now() - lastPress.at < PRESS_FRESH_MS ? lastPress.rect : null;
      growFrom(panel.current, pressed ?? (before && before !== document.body && before.isConnected ? before : null));
    }
    // A control that goes away once it has done its job, like "Use what was measured" after it has,
    // would leave focus on nothing, where Escape and Tab no longer reach this overlay. Focus comes back
    // to the overlay itself instead, as it does when a notice's own button goes.
    const own = panel.current;
    const lost = new MutationObserver(() => {
      const at = document.activeElement;
      const gone = !at || at === document.body || (own?.contains(at) && (at as HTMLButtonElement).disabled);
      if (gone && own?.isConnected && overlayStack[overlayStack.length - 1] === mine) own.focus({ preventScroll: true });
    });
    // a pressed button that turns itself off while it works (Save it, then Saving...) drops focus too
    if (own) lost.observe(own, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'hidden', 'inert'] });
    return () => {
      // the exit animation plays on a copy, since whoever opened this has already let it go
      exitGhost(mine, kind === 'dialog' ? '--motion-exit-dialog' : '--motion-exit-drawer');
      lost.disconnect();
      if (--openOverlays === 0) document.body.style.overflow = previousOverflow;
      if (mine) {
        const at = overlayStack.indexOf(mine);
        if (at >= 0) overlayStack.splice(at, 1);
      }
      syncInert();
      const replacement = !before?.isConnected && beforeKey
        ? document.querySelector<HTMLElement>(`[data-focus-key="${CSS.escape(beforeKey)}"]`)
        : null;
      // Restoring focus must not also restore the browser's idea of where the
      // opener ought to be. The sheet locks body scrolling while it is open;
      // a plain focus() after unlocking can scroll a long Library back to the
      // opener even though that row is already visible at the preserved place.
      // An overlay opened by a shortcut had nothing real behind it: back to the page's main heading,
      // never the content container, which NVDA would read out in full (EX-0131-02).
      returnFocus(before, replacement);
      // Unlocking body overflow must not reset the long Library's scroll position.
      // Route changes deliberately choose their own scroll position, so leave those alone.
      if (openOverlays === 0 && window.location.href === beforeScroll.url) {
        window.scrollTo(beforeScroll.x, beforeScroll.y);
      }
    };
  }, []);
  const keys = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.stopPropagation();
      onClose();
      return;
    }
    // A sheet that keeps the chrome (SF-0203-06) leaves the tab bar and mini-player reachable, so Tab
    // may leave it for them; only the rest of the page is inert.
    if (event.key !== 'Tab' || !panel.current || keepsChrome) return;
    const items = [...panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((node) => canFocusInOverlay(node, panel.current));
    if (!items.length) {
      event.preventDefault();
      return;
    }
    const [first, last] = [items[0], items[items.length - 1]];
    const at = document.activeElement;
    if (event.shiftKey && (at === first || at === panel.current)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && at === last) {
      event.preventDefault();
      first.focus();
    }
  };
  return createPortal(
    <div ref={holder} className={`overlay overlay-${kind}${keepsChrome ? ' overlay-keeps-chrome' : ''}${className ? ` ${className}` : ''}`} data-keeps-chrome={keepsChrome ? 'true' : undefined} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div ref={panel} className="overlay-panel" role={role} aria-modal={keepsChrome ? undefined : 'true'} aria-labelledby={titleId} aria-describedby={describedBy} tabIndex={-1} onKeyDown={keys}>
        {grabber}
        <header className="overlay-head">
          <h2 id={titleId}>{title}</h2>
          <button className="overlay-close" aria-label="Close" title="Close" onClick={onClose}><Icon name="close" /></button>
        </header>
        <div className="overlay-body">{children}</div>
        {footer && <footer className="overlay-foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export function Dialog(props: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; className?: string; role?: 'dialog' | 'alertdialog'; describedBy?: string }) {
  return <Overlay kind="dialog" {...props} />;
}

/** From the side on a wide screen, from the bottom on a phone. */
export function Drawer(props: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; keepsChrome?: boolean; className?: string }) {
  return <Overlay kind="drawer" {...props} />;
}

/** Nearly the whole screen, for something that needs the room. */
export function Workspace(props: { title: string; onClose: () => void; children: ReactNode }) {
  return <Overlay kind="workspace" {...props} />;
}

export function Sheet(props: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; keepsChrome?: boolean; className?: string; grabber?: ReactNode }) {
  return <Overlay kind="sheet" {...props} />;
}

/** How close to the window's edge a menu or a tooltip may come. */
const WINDOW_EDGE = 8;

/** The window's width without a classic scrollbar, which nothing can be drawn under. */
function windowRoom() {
  return Math.min(window.innerWidth, document.documentElement.clientWidth || window.innerWidth);
}

/** A menu's list hangs under its button from the button's right edge, as the stylesheet puts it, and
 * moves along only as far as keeps all of it inside the window. Flipping it to the button's left
 * edge instead ran it off the other side when the button sat near the middle of a 320 px screen
 * (T-20261201-bd41). It opens upwards when there is no room below. Measured with offsets, which
 * leave out the opening animation's scale. */
export function keepMenuInWindow(list: HTMLElement, holder: HTMLElement) {
  for (const side of ['left', 'right', 'top', 'bottom', 'marginTop', 'marginBottom', 'minWidth', 'maxWidth'] as const) list.style[side] = '';
  if (!list.offsetWidth || !list.offsetHeight) return;
  const room = windowRoom();
  if (list.offsetWidth > room - WINDOW_EDGE * 2) {
    list.style.minWidth = '0';
    list.style.maxWidth = `${room - WINDOW_EDGE * 2}px`;
  }
  const base = holder.getBoundingClientRect();
  const left = base.left + list.offsetLeft;
  const fitted = Math.max(WINDOW_EDGE, Math.min(left, room - WINDOW_EDGE - list.offsetWidth));
  if (Math.abs(fitted - left) >= 0.5) {
    list.style.right = 'auto';
    list.style.left = `${fitted - base.left}px`;
  }
  const top = base.top + list.offsetTop;
  if (top + list.offsetHeight > window.innerHeight - 16 && top > list.offsetHeight) {
    list.style.top = 'auto';
    list.style.bottom = '100%';
    list.style.marginTop = '0';
    list.style.marginBottom = 'var(--space-1)';
  }
}

/** A tooltip starts at its control's left edge and above it, as the stylesheet puts it, and moves
 * along (or under the control) only as far as keeps all of it inside the window: the Next button's
 * ran 111 px off a 320 px screen (T-20261201-b1a1). Measured as it will be drawn, so it is right
 * even before the hover or focus that shows it has been applied. */
export function keepTipInWindow(tip: HTMLElement) {
  const anchor = tip.parentElement;
  if (!anchor) return;
  tip.style.left = '';
  tip.style.top = '';
  tip.style.bottom = '';
  if (tip.hidden) return;
  const display = tip.style.display;
  tip.style.visibility = 'hidden';
  tip.style.display = 'block';
  const width = tip.offsetWidth;
  const height = tip.offsetHeight;
  tip.style.display = display;
  tip.style.visibility = '';
  if (!width) return;
  const place = anchor.getBoundingClientRect();
  const fitted = Math.max(WINDOW_EDGE, Math.min(place.left, windowRoom() - WINDOW_EDGE - width));
  if (Math.abs(fitted - place.left) >= 0.5) tip.style.left = `${fitted - place.left}px`;
  // the 6 px between the control and the tooltip are the stylesheet's (styles/shell.css .tooltip)
  if (place.top - height - 6 < WINDOW_EDGE && place.bottom + height + 6 <= window.innerHeight - WINDOW_EDGE) {
    tip.style.bottom = 'auto';
    tip.style.top = 'calc(100% + 6px)';
  }
}

/** A small list of actions behind one button, usable with the keyboard. */
export function Menu({ label, children, className, title }: { label: ReactNode; children: ReactNode; className?: string; title?: string }) {
  const [open, setOpen] = useState(false);
  const holder = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const firstOnOpen = useRef<'first' | 'last'>('first');
  const shown = usePresence<HTMLDivElement>(open);
  // The feel (ADR-0477): the list grows out of its button, and the very first time it opens its
  // items arrive one after another. Both are no-ops with the feel's motion off.
  const openedBefore = useRef(false);
  useLayoutEffect(() => {
    if (!open) return;
    const list = shown.ref.current;
    if (list && holder.current && typeof window !== 'undefined') keepMenuInWindow(list, holder.current);
    growFrom(list, opener.current);
    if (!openedBefore.current) staggerIn(list);
    openedBefore.current = true;
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (event: MouseEvent) => {
      if (!holder.current?.contains(event.target as Node)) setOpen(false);
    };
    // a window that changes size under an open menu keeps it inside
    const again = () => { if (shown.ref.current && holder.current) keepMenuInWindow(shown.ref.current, holder.current); };
    window.addEventListener('resize', again);
    document.addEventListener('mousedown', away);
    const items = holder.current?.querySelectorAll<HTMLElement>('[role="menu"] button:not([disabled])');
    if (items?.length) items[firstOnOpen.current === 'last' ? items.length - 1 : 0].focus();
    return () => {
      document.removeEventListener('mousedown', away);
      window.removeEventListener('resize', again);
    };
  }, [open]);
  const keys = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      // Only the open menu owns Escape; a closed trigger must not prevent an
      // enclosing dialog or sheet from handling it.
      if (!open) return;
      event.stopPropagation();
      setOpen(false);
      opener.current?.focus();
      return;
    }
    if (event.key === 'Tab' && open) {
      // The focused item is about to unmount. If Tab is allowed to find the
      // next stop from a removed node, focus can fall to the document body.
      // Choose the next real stop relative to the trigger, outside this menu.
      const buttons = [...document.querySelectorAll<HTMLElement>(FOCUSABLE)]
        .filter((node) => (node === opener.current || !holder.current?.contains(node))
          && !node.closest('[hidden], [inert], [aria-hidden="true"]')
          && getComputedStyle(node).display !== 'none'
          && getComputedStyle(node).visibility !== 'hidden');
      const at = buttons.indexOf(opener.current!);
      const next = buttons[(at + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length];
      if (next && next !== opener.current) {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
        next.focus();
      } else {
        setOpen(false);
      }
      return;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    if (!open) {
      event.preventDefault();
      firstOnOpen.current = event.key === 'ArrowUp' || event.key === 'End' ? 'last' : 'first';
      setOpen(true);
      return;
    }
    const items = [...(holder.current?.querySelectorAll<HTMLElement>('[role="menu"] button:not([disabled])') ?? [])];
    if (!items.length) return;
    event.preventDefault();
    const at = items.indexOf(document.activeElement as HTMLElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (at + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
    items[next].focus();
  };
  return (
    <div className={`menu ${className ?? ''}`} ref={holder} onKeyDown={keys}>
      <button ref={opener} type="button" title={title} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={() => { firstOnOpen.current = 'first'; setOpen(!open); }}>{label}</button>
      {shown.present && (
        // a press on anything inside closes it, because each item is the end of the job
        <MenuList
          listRef={shown.ref}
          id={shown.closing ? undefined : menuId}
          role="menu"
          className="menu-list"
          data-motion="pop"
          data-closing={shown.closing ? '' : undefined}
          aria-hidden={shown.closing || undefined}
          inert={shown.closing || undefined}
          onClick={() => { if (!shown.closing) { setOpen(false); returnFocus(opener.current); } }}
        >{children}</MenuList>
      )}
    </div>
  );
}

/** The open menu's list. A component of its own so its one sliding highlight starts and stops with
 * it; the highlight's mark is the last child, hidden from everyone and drawn only with the feel on. */
function MenuList({ listRef, children, ...rest }: HTMLAttributes<HTMLDivElement> & { listRef: RefObject<HTMLDivElement | null>; inert?: boolean; 'data-motion'?: string; 'data-closing'?: string }) {
  useListHighlight(listRef, 'button');
  return <div ref={listRef} {...rest} data-indicator-shape="fill">{children}<span className={INDICATOR_CLASS} aria-hidden="true" /></div>;
}

/** When the last tooltip went away. A neighbour's tooltip opened soon after shows at once instead
 * of waiting again (ADR-0477), as moving along a toolbar reads its labels one after another. */
let tooltipLeftAt = -Infinity;
const TOOLTIP_WARM_MS = 300;

/** A few words about a control, for a pointer resting on it or the keyboard reaching it. Escape
 * puts it away without moving focus, and the pointer can move onto it to read it. */
export function Tooltip({ text, children }: { text: string; children: ReactElement<{ 'aria-describedby'?: string }> }) {
  const id = useId();
  const [dismissed, setDismissed] = useState(false);
  const shown = usePresence<HTMLSpanElement>(!dismissed);
  // with the feel's motion on the first tooltip waits a moment (styles/feel-components.css) and a
  // neighbour reached soon after shows at once
  const [warm, setWarm] = useState(false);
  // kept inside the window whenever it is about to show, and when the window changes size under it
  const place = () => { if (shown.ref.current) keepTipInWindow(shown.ref.current); };
  useEffect(() => {
    const again = () => {
      const anchor = shown.ref.current?.parentElement;
      if (anchor?.matches(':hover, :focus-within')) place();
    };
    window.addEventListener('resize', again);
    return () => window.removeEventListener('resize', again);
  }, []);
  return (
    <span
      className="tooltip-anchor"
      data-warm={warm || undefined}
      onMouseEnter={() => {
        setWarm(feelOn('motion') && Date.now() - tooltipLeftAt < TOOLTIP_WARM_MS);
        place();
      }}
      onFocus={place}
      onMouseLeave={() => {
        tooltipLeftAt = Date.now();
        setWarm(false);
        setDismissed(false);
      }}
      onBlur={() => setDismissed(false)}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !dismissed) {
          // A tooltip is the innermost dismissible UI. Do not close its parent
          // dialog on the same Escape press.
          event.stopPropagation();
          setDismissed(true);
        }
      }}
    >
      {cloneElement(children, {
        'aria-describedby': [children.props['aria-describedby'], dismissed ? null : id].filter(Boolean).join(' ') || undefined,
      })}
      <span ref={shown.ref} role="tooltip" id={id} className="tooltip" data-motion="pop" data-closing={shown.closing ? '' : undefined} hidden={!shown.present}>{text}</span>
    </span>
  );
}

let say: (words: string) => void = () => {};
let lastSaid = '';
let lastSaidAt = -Infinity;
const REPEAT_AFTER_MS = 8000;

/** Tell a screen reader something once, without interrupting the music with a running commentary. The
 * same words again soon after aren't news, so they aren't repeated. */
export function announce(words: string) {
  const moment = Date.now();
  if (words === lastSaid && moment - lastSaidAt < REPEAT_AFTER_MS) return;
  lastSaid = words;
  lastSaidAt = moment;
  say(words);
}

/** Outside the page, so it can still speak while a dialog has the page inert. */
export function LiveRegion() {
  const [words, setWords] = useState('');
  useEffect(() => {
    let wait: number | undefined;
    say = (next) => {
      setWords('');
      window.clearTimeout(wait);
      wait = window.setTimeout(() => setWords(next), 30);
    };
    return () => {
      window.clearTimeout(wait);
      lastSaid = '';
      say = () => {};
    };
  }, []);
  return createPortal(<div className="visually-hidden" aria-live="polite" role="status">{words}</div>, document.body);
}
