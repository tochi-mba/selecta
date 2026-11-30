import type { PlaceCounts } from '../api';
import { holdsHostedStorage, isOverQuota, overBy, type Account } from './api';

/** What Workspace says about an account's Cloud storage (library.places).
 *
 * An account with Cloud storage keeps the songs it uploads in its cloud library, so a Workspace
 * that spoke only of this browser told it half the story. The shell hands these facts over only
 * for an account that holds Cloud storage and only with library.places on; without them every
 * Workspace tab reads as it did. The figures are the server's own, the ones Plan & billing draws.
 */
export type CloudStorageFacts = {
  used: number;
  /** the plan's allowance; 0 when the account may no longer add to what it has stored */
  limit: number;
  over: boolean;
  overBy: number;
  /** where Upload music is, or null when this account cannot upload now */
  uploadPath: string | null;
};

export function cloudStorageFacts(account: Account, uploadPath: string | null): CloudStorageFacts | null {
  if (!holdsHostedStorage(account)) return null;
  const storage = account.usage?.storage;
  const over = isOverQuota(account);
  return {
    used: storage?.used_bytes ?? account.entitlement.storage_used_bytes,
    limit: storage?.limit_bytes ?? account.entitlement.storage_limit_bytes,
    over,
    overBy: over ? overBy(account) : 0,
    uploadPath,
  };
}

/** Songs that can play in this browser: the ones on this device and the ones in the cloud library,
 * a song in both counted once. Null without place counts. */
export function playableAnywhereHere(places: PlaceCounts | undefined): number | null {
  return places ? places.here + places.cloud - places.both : null;
}
