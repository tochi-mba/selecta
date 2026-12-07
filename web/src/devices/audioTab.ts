// ADR-0475 F, one device, many tabs: the server decides which device plays, and this decides
// which tab of that device makes the sound. Two tabs of one browser share one device id, so
// without this both could take the speaker's part and play at once (an echo; reproduced with
// two pages in one browser before this existed).
//
// - The audio tab holds a Web Lock (`navigator.locks`) for as long as it makes sound. The lock
//   frees itself when that tab closes, crashes or is discarded.
// - A tab that wants to play because the person pressed something here asks the holder to let go
//   over a BroadcastChannel; the holder stops its sound first, then releases, and only then does
//   the new tab get the lock: never two at once, even for a moment.
// - A tab that would start by itself (a reload of the speaker's tab, an ask from another device)
//   takes the lock only if nobody holds it.
// - Without Web Locks the tab plays as before (every Chromium, Firefox and Safari in use has them).

type Locks = {
  request: (name: string, options: { ifAvailable?: boolean; signal?: AbortSignal }, run: (lock: unknown) => Promise<unknown>) => Promise<unknown>;
};
type Channel = { postMessage: (data: unknown) => void; addEventListener: (type: 'message', listener: (event: MessageEvent) => void) => void; close: () => void };

/** Off unless `localStorage['selecta.debug.tabs']` is set: each step of a hand-over, for the
 * harness that proves two tabs never sound at once. */
export function tabLog(...words: unknown[]): void {
  try { if (localStorage.getItem('selecta.debug.tabs')) console.info('[tabs]', ...words); } catch { /* no storage: no log */ }
}

/** This page, among the tabs of this browser: a take from this same page (the hosted mix taking
 * the sound from the browser mix beside it) is not "another tab". */
const PAGE = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

/** How recent a 'released' message must be to explain the lock coming free. */
const RELEASED_WITHIN_MS = 10_000;

export type AudioTab = {
  /** Make this the audio tab. `takeOver`: the person pressed here, so another tab is asked to
   * stop first; otherwise only a free lock is taken. True when this tab may make sound. */
  claim: (takeOver: boolean) => Promise<boolean>;
  /** Let go (this tab stopped making sound). */
  release: () => void;
  holds: () => boolean;
  /** Wait until no tab holds the sound (the audio tab closed, crashed or was discarded), then
   * hold it here. Resolves false if `signal` is aborted first. */
  waitFree: (signal: AbortSignal) => Promise<boolean>;
  /** Called when another player took the sound: stop now, synchronously. `here` is true when the
   * player that took it is on this same page (not another tab). */
  onTaken: (stop: (here: boolean) => void) => void;
  /** T-20261125-13c6: the tab that held the sound last said it let go on purpose (it stopped
   * playing), rather than closing; false when it closed, crashed or was discarded. */
  stoppedThere: () => boolean;
  close: () => void;
};

export function audioTab(workspaceId: string, deps: { locks?: Locks | null; channel?: Channel | null; lock?: string; page?: string } = {}): AudioTab {
  // `lock`: a player with a one-tab rule of its own. The hosted mix uses the default: it and the
  // browser mix are one sound, so starting either anywhere stops the other everywhere.
  const name = `${deps.lock ?? 'selecta-audio'}:${workspaceId}`;
  const locks: Locks | null = deps.locks !== undefined ? deps.locks : (typeof navigator !== 'undefined' && 'locks' in navigator ? (navigator as unknown as { locks: Locks }).locks : null);
  const channel: Channel | null = deps.channel !== undefined ? deps.channel : (typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(name) : null);
  const page = deps.page ?? PAGE;
  let letGo: (() => void) | null = null;
  let stopHere: (here: boolean) => void = () => undefined;
  // a press waiting its turn for the lock (`claim(true)`); answered by whichever of this tab's
  // requests gets the lock first
  let pressWaiting: ((held: boolean) => void) | null = null;

  // T-20261125-13c6: when another tab last said it let go on purpose (ms), so the one that
  // carries on can say it stopped rather than closed
  let releasedAt = 0;
  const free = () => { const go = letGo; letGo = null; go?.(); };
  // an ordinary let-go is said first, so a tab waiting for the sound knows it was not a close
  const release = () => { if (letGo) channel?.postMessage({ kind: 'released', from: page }); free(); };
  channel?.addEventListener('message', (event) => {
    tabLog('message received', JSON.stringify(event.data), 'holding:', !!letGo);
    const data = event.data as { kind?: string; from?: string } | null;
    if (data?.kind === 'released' && data.from !== page) { releasedAt = Date.now(); return; }
    if (data?.kind !== 'take' || !letGo) return;
    // stop the sound before the lock is free, so the new tab can never overlap this one
    stopHere(data.from === page);
    tabLog('stopped; releasing');
    release();
  });

  const hold = (ifAvailable: boolean) => new Promise<boolean>((granted) => {
    void locks!.request(name, ifAvailable ? { ifAvailable: true } : {}, (lock) => {
      if (!lock) { tabLog('lock busy'); granted(false); return Promise.resolve(); }
      tabLog('lock granted');
      return new Promise<void>((free) => { letGo = free; granted(true); });
    }).catch(() => granted(false));
  });

  /** A press's turn for the lock. This tab may already be queued for it by `waitFree` (another
   * tab was playing), and Web Locks grant in order, so that earlier wait is served first: it
   * answers the press too, and the press's own request leaves the queue. Without this the press
   * waited behind its own tab for ever, and every later press was ignored as "still claiming"
   * (staging, 2026-11-30: Play and Carry on here did nothing after Play in this tab instead). */
  const holdForPress = () => new Promise<boolean>((granted) => {
    const stop = new AbortController();
    let settled = false;
    const finish = (held: boolean) => { if (settled) return; settled = true; pressWaiting = null; granted(held); };
    pressWaiting = (held) => { stop.abort(); finish(held); };
    void locks!.request(name, { signal: stop.signal }, () => {
      // the wait already answered this press: hand the lock straight back
      if (settled) return Promise.resolve();
      tabLog('lock granted');
      return new Promise<void>((free) => { letGo = free; finish(true); });
    }).catch(() => finish(letGo !== null));
  });

  return {
    claim: async (takeOver) => {
      if (!locks) return true;
      if (letGo) return true;
      if (await hold(true)) return true;
      if (!takeOver) return false;
      tabLog('asking the audio tab to let go');
      channel?.postMessage({ kind: 'take', from: page });
      return holdForPress();
    },
    release,
    holds: () => !locks || letGo !== null,
    waitFree: (signal) => new Promise<boolean>((granted) => {
      if (!locks) { granted(false); return; }
      if (letGo) { granted(true); return; }
      void locks.request(name, { signal }, () => new Promise<void>((free) => { letGo = free; tabLog('lock free; held here'); granted(true); pressWaiting?.(true); }))
        .catch(() => granted(false));
    }),
    onTaken: (stop) => { stopHere = stop; },
    stoppedThere: () => Date.now() - releasedAt < RELEASED_WITHIN_MS,
    close: () => { free(); channel?.close(); },
  };
}

/** One tab per browser answers what arrives for this device (asks to play from another device):
 * the first tab open holds a lock for its whole life, and the next in line takes over when it
 * closes. Without Web Locks every tab answers, as before. */
export function houseTab(workspaceId: string, locks: Locks | null = typeof navigator !== 'undefined' && 'locks' in navigator ? (navigator as unknown as { locks: Locks }).locks : null) {
  let mine = !locks;
  let closed = false;
  let letGo: (() => void) | null = null;
  if (locks) {
    // a lock the browser refuses (locks unusable here) answers as a browser without Web Locks does
    void locks.request(`selecta-house:${workspaceId}`, {}, () => new Promise<void>((free) => { mine = true; letGo = free; })).catch(() => { if (!closed) mine = true; });
  }
  return { holds: () => mine, close: () => { closed = true; mine = false; letGo?.(); } };
}
