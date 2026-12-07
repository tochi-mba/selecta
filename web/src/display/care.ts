// The big screen's care for a TV left on for days, and the cover it may draw (T-20261125-1b96,
// T-20261125-2eb8). Kept apart from main.ts, which starts the page when it loads.

/** `rooms.screen_care`, as the server sends it. */
export type ScreenCare = { care?: boolean; dim_after_s?: number };

/** Only a cover from our own origin's catalogue route is drawn; anything else is ignored. */
export function safeCoverUrl(url: string | null | undefined): string | null {
  return typeof url === 'string' && /^\/api\/catalog\/art\/[A-Za-z0-9-]+\/(250|500|1200)$/.test(url) ? url : null;
}

/** T-20261125-1b96: a TV left on for days. With `screen` sent (rooms.screen_care) the page keeps
 * a safe margin for overscan and dims once no music has played for `dim_after_s`; any song
 * brings it straight back. Without it, nothing changes. */
export function careFor(screen: ScreenCare | null | undefined, playing: boolean, now: number, since: number): { care: boolean; rest: boolean } {
  if (!screen?.care) return { care: false, rest: false };
  const after = Math.max(60, screen.dim_after_s ?? 600) * 1000;
  return { care: true, rest: !playing && now - since >= after };
}

