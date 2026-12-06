import { useCallback, useEffect, useRef, useState } from 'react';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { apiOrigin } from './api';

/** One banner staff published in the console (GET /api/status-banner, src/selecta/admin). */
export type StatusBanner = {
  id: string;
  text: string;
  level: 'info' | 'maintenance' | 'incident';
  dismissable: boolean;
};

const LEVEL_WORDS: Record<StatusBanner['level'], string> = {
  info: 'News',
  maintenance: 'Planned maintenance',
  incident: 'Service problem',
};

/** How often the banner is asked for again while a page is open. */
export const STATUS_BANNER_POLL_MS = 5 * 60 * 1000;

export async function fetchStatusBanner(fetcher: typeof fetch = fetch): Promise<StatusBanner | null> {
  try {
    const response = await fetcher(`${apiOrigin}/api/status-banner`, { credentials: 'include' });
    if (!response.ok) return null;
    const body = await response.json() as { banner?: StatusBanner | null };
    const banner = body?.banner ?? null;
    return banner && typeof banner.text === 'string' && banner.text ? banner : null;
  } catch {
    return null;
  }
}

/** cloud.status_banner: the banner staff publish from the console's Communications page, asked
 * for when the shell opens and every few minutes after while the page is on screen (useVisiblePoll:
 * nothing is asked while the tab is hidden, and once at once on return). Null when there is none,
 * the flag is off or the service cannot say. */
export function useStatusBanner(on: boolean, fetcher?: typeof fetch): StatusBanner | null {
  const [banner, setBanner] = useState<StatusBanner | null>(null);
  // false once the flag goes off or the shell closes, so a late answer is dropped
  const live = useRef(false);
  const load = useCallback(
    () => fetchStatusBanner(fetcher).then((next) => { if (live.current) setBanner(next); }),
    [fetcher],
  );
  useEffect(() => {
    live.current = on;
    if (!on) { setBanner(null); return undefined; }
    void load();
    return () => { live.current = false; };
  }, [on, load]);
  useVisiblePoll(load, STATUS_BANNER_POLL_MS, on);
  return banner;
}

/** The banner above a Cloud page, for every signed-in member. An incident is an alert; info and
 * maintenance are a status. A dismissable banner can be put away for as long as the shell stays
 * open; a new banner (another id) shows again. */
export function StatusBannerLine({ banner }: { banner: StatusBanner | null }) {
  const [dismissed, setDismissed] = useState<string | null>(null);
  if (!banner || banner.id === dismissed) return null;
  const incident = banner.level === 'incident';
  return (
    <p className={incident ? 'warn' : undefined} role={incident ? 'alert' : 'status'} data-status-banner={banner.level}>
      <strong>{LEVEL_WORDS[banner.level] ?? 'News'}:</strong> {banner.text}
      {banner.dismissable && <> <button type="button" onClick={() => setDismissed(banner.id)}>Dismiss</button></>}
    </p>
  );
}
