import { flagOn } from '../flags';
import { ConnectionState, getConnection, subscribe } from './connection';

// `cloud.connection_reports`: tell the server, in the background, how this tab's connection to
// SelectaDJ went, so staff see flapping on the console's Service health page and an alert can
// fire when many browsers lose the service at once.
//
// It only listens to the one connection store (connection.ts); it never changes it and never
// goes through the request layer that feeds it, so a report can never make the banner flap.
// An episode starts when the store leaves `online` (`unreachable`: the network is there but
// SelectaDJ's service is not answering; `offline`: the browser has no network) and ends when it
// is back (`back`), or when the page closes first (`open`). A report holds only the kind, how long
// it lasted, how it ended and how many seconds ago: no address, no page, no device, nothing about
// the person beyond the account the request already names.
//
// Episodes go in batches: the first one 10 seconds after a return, so a burst of short episodes
// is one request, then at most one request every 10 seconds; at most 20 episodes a request, and at
// most 40 held. When the page is hidden for good (`pagehide`) whatever is held goes at once as a
// `keepalive` request, which outlives the page. `navigator.sendBeacon` cannot be used: it cannot
// carry the sign-in header every Cloud API route needs. A refusal (the flag off for the account,
// or the rate limit) drops that batch; a 403 stops reports for this page.

export const CONNECTION_REPORTS_FLAG = 'cloud.connection_reports';
export const BATCH_WAIT_MS = 10_000;
export const MAX_EPISODES = 20;
const MAX_HELD = MAX_EPISODES * 2;

type Kind = 'unreachable' | 'offline';
export type Episode = { kind: Kind; lasted_ms: number; ended: 'back' | 'open'; ago_s: number };
type Held = { kind: Kind; lasted_ms: number; ended: 'back' | 'open'; at: number };
/** Sends one report body; `keepalive` when the page is going away. */
export type SendReport = (body: string, keepalive: boolean) => Promise<unknown>;

/** Start reporting this tab's connection episodes. Returns the stop. */
export function startConnectionReports(send: SendReport, now: () => number = Date.now): () => void {
  let open: { kind: Kind; since: number } | null = null;
  let held: Held[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  let lastSent = -Infinity;
  let refused = false;

  const hold = (episode: Held) => {
    held.push(episode);
    if (held.length > MAX_HELD) held = held.slice(-MAX_HELD);
  };

  const schedule = () => {
    if (timer !== undefined || refused || !held.length) return;
    const wait = Math.max(BATCH_WAIT_MS, lastSent + BATCH_WAIT_MS - now());
    timer = setTimeout(() => { timer = undefined; flush(false); }, wait);
  };

  const flush = (leaving: boolean) => {
    if (refused || !held.length) return;
    if (!flagOn(CONNECTION_REPORTS_FLAG)) { held = []; return; }
    // nothing reaches the service while the connection is down; the next return sends it
    if (!leaving && getConnection().status !== 'online') return;
    const batch = held.slice(0, MAX_EPISODES);
    held = held.slice(MAX_EPISODES);
    lastSent = now();
    const episodes: Episode[] = batch.map((item) => ({
      kind: item.kind, lasted_ms: Math.max(0, Math.round(item.lasted_ms)), ended: item.ended,
      ago_s: Math.min(86_400, Math.max(0, Math.round((lastSent - item.at) / 1000))),
    }));
    send(JSON.stringify({ episodes }), leaving).catch((problem: unknown) => {
      if ((problem as { status?: number } | null)?.status === 403) refused = true;
    });
    if (!leaving) schedule();
  };

  const changed = () => {
    const state = getConnection() as ConnectionState & { downFor?: number };
    if (state.status !== 'online') {
      if (!open) open = { kind: state.status, since: state.since ?? now() };
      else if (state.status === 'unreachable') open.kind = 'unreachable';
      return;
    }
    if (!open) return;
    const ended = now();
    // the store's own measure of the outage (feat/after-204) when it has one, else ours
    const lasted = typeof state.downFor === 'number' && state.downFor > 0 ? state.downFor : ended - open.since;
    hold({ kind: open.kind, lasted_ms: lasted, ended: 'back', at: ended });
    open = null;
    schedule();
  };

  const leaving = () => {
    if (open) {
      const at = now();
      hold({ kind: open.kind, lasted_ms: at - open.since, ended: 'open', at });
      open = null;
    }
    if (timer !== undefined) { clearTimeout(timer); timer = undefined; }
    flush(true);
  };

  const unsubscribe = subscribe(changed);
  changed();
  if (typeof window !== 'undefined') window.addEventListener('pagehide', leaving);
  return () => {
    unsubscribe();
    if (typeof window !== 'undefined') window.removeEventListener('pagehide', leaving);
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
  };
}
