import { useState } from 'react';
import { Icon } from '../ui/Icon';
import { showToast } from '../ui/toasts';
import { setFavourite, useTaste } from './taste';
import './taste.css';

// The heart on Listen and on Library rows (`learning.favourites`): one press makes the song a
// favourite, which the account's mixes lean towards; another takes it back. It is drawn only once
// the account's taste has been read, so it never claims a choice it does not know, and never in
// Local mode, which keeps no favourites.

export function FavouriteHeart({ songId, name, size = 'toolbar' }: {
  songId: number;
  /** the song's words for the label: "Ocean by Kai" */
  name: string;
  size?: 'toolbar' | 'standard';
}) {
  const taste = useTaste();
  const [busy, setBusy] = useState(false);
  if (!taste.favourites) return null;
  const on = taste.isFavourite(songId);
  const press = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await setFavourite(songId, !on);
    } catch {
      showToast(on ? 'Couldn’t take it out of your favourites. Try again.' : 'Couldn’t add it to your favourites. Try again.', { tone: 'problem' });
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" className="icon-button favourite-heart" data-size={size} aria-pressed={on} aria-busy={busy || undefined}
      aria-label={on ? `Take ${name} out of your favourites` : `Add ${name} to your favourites`}
      title={on ? 'In your favourites' : 'Add to favourites'} onClick={() => void press()}>
      <Icon name="heart" size={size} />
    </button>
  );
}

/** "You often skip this", quietly beside a song being chosen, from the account's taste. */
export function OftenSkipped({ songId }: { songId: number }) {
  const taste = useTaste();
  if (!taste.listening || !taste.isOftenSkipped(songId)) return null;
  return <small className="often-skipped">You often skip this</small>;
}
