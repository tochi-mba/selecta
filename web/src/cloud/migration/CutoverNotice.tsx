import { useState } from 'react';

/** The one cutover notice for grandfathered hosted accounts (ADR-0465 BF-0465-04).
 *
 * Calm on purpose: what is still theirs and the one thing that changed, in one line. No countdown,
 * no deprecation words, no pressure. Once dismissed it never comes
 * back on this browser; the record is kept per account in localStorage, inside try/catch, and a
 * browser that refuses storage simply shows it again next visit, which is harmless. */

export const CUTOVER_NOTICE_PREFIX = 'selecta.cutover-notice.';
const key = (accountId: string) => `${CUTOVER_NOTICE_PREFIX}${accountId}`;

function wasDismissed(accountId: string): boolean {
  try {
    return localStorage.getItem(key(accountId)) === 'dismissed';
  } catch {
    return false;
  }
}

function remember(accountId: string) {
  try {
    localStorage.setItem(key(accountId), 'dismissed');
  } catch {
    // shown again next visit; nothing else depends on it
  }
}

/** Which note this account gets, decided once and kept: an account that already held hosted
 * music is grandfathered ("Nothing has changed"); one granted Cloud storage with nothing stored
 * yet is new to it ("Cloud storage is on"). Kept so an upload never swaps the note it was shown. */
function noteKind(accountId: string, storedBytes: number): 'grandfathered' | 'granted' {
  const kindKey = `${key(accountId)}.kind`;
  try {
    const kept = localStorage.getItem(kindKey);
    if (kept === 'grandfathered' || kept === 'granted') return kept;
    const decided = storedBytes > 0 ? 'grandfathered' : 'granted';
    localStorage.setItem(kindKey, decided);
    return decided;
  } catch {
    return storedBytes > 0 ? 'grandfathered' : 'granted';
  }
}

/** One line in the notices above the page, with Dismiss (T-20261124-a096). It was a card of three
 * paragraphs that pushed every page's own content below the fold until dismissed, and with
 * cloud.status_line it floated over the page heading; the one-line form, once only under
 * cloud.page_layout, is now the only one. */
export function CutoverNotice({ accountId, storedBytes = 1 }: { accountId: string; storedBytes?: number }) {
  const [hidden, setHidden] = useState(() => wasDismissed(accountId));
  const [kind] = useState(() => noteKind(accountId, storedBytes));
  if (hidden) return null;
  const dismiss = () => {
    remember(accountId);
    setHidden(true);
  };
  // an account new to Cloud storage had no cloud library before, so "still here" is not its line
  const words = kind === 'granted'
    ? 'Cloud storage is on for your account. Songs you upload play on all your devices.'
    : 'Your cloud library, your mixes and your plan are all still here. Make a Mix is now the same mixer every account has.';
  return <p className="cloud-cutover-line" role="status">{words} <button type="button" onClick={dismiss}>Dismiss</button></p>;
}
