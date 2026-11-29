import { useEffect, useState } from 'react';
import type { MixItem } from '../api';
import type { SourceBook, SourceEntry } from '../media';
import { PageLink } from '../shell/PageLink';
import { countOf } from '../ui/format';
import { Icon } from '../ui/Icon';

/** Where each queued song plays from (ADR-0465, BF-0465-03): this device, the hosted library,
 * or not at all with the reason. Filled as the engine resolves songs, so a song not reached yet
 * says so instead of guessing. */

export const SOURCE_WORDS = {
  device: 'From this device',
  hosted: 'From your cloud library',
  pending: 'Checked when it comes up',
} as const;

export function sourceWords(entry: SourceEntry | undefined): string {
  if (!entry) return SOURCE_WORDS.pending;
  if (entry.source === 'unavailable') return entry.reason;
  return SOURCE_WORDS[entry.source];
}

/** What the banner says when songs can't play, by where the account keeps its music. With no music
 * on its devices (`cloudOnly`) nothing is said about a browser or a folder: the songs play from the
 * cloud library, so one that can't play was removed from there or can't be reached. */
export function cannotPlayWords(missing: number, total: number, cloudOnly: boolean): { title: string; detail: string } {
  if (cloudOnly) {
    return {
      title: missing === total ? 'This mix’s songs can’t be played from your cloud library right now.' : `${missing} of these ${countOf(total, 'song')} can’t be played from your cloud library right now.`,
      detail: 'Check your connection. A song removed from your cloud library needs uploading again.',
    };
  }
  return {
    title: missing === total ? 'This browser hasn’t been given this mix’s music yet.' : `This browser hasn’t been given ${missing} of these ${countOf(total, 'song')} yet.`,
    detail: 'Each browser needs your music folder once.',
  };
}

/** `problemsOnly`: an account whose music is all on its own devices has one source, so the list
 * appears only when a song can't play, and names just those songs. */
export function QueueSources({ mix, book, problemsOnly = false, nothingPlays = false, cloudOnly }: {
  mix: readonly Pick<MixItem, 'song_id' | 'artist' | 'title'>[]; book: SourceBook; problemsOnly?: boolean;
  /** The player stopped because no song left in the mix can be opened here. */
  nothingPlays?: boolean;
  /** cloud.one_shell: no music on this account's devices; `upload` is where songs are added */
  cloudOnly?: { upload: string | null };
}) {
  const [, redraw] = useState(0);
  useEffect(() => book.subscribe(() => redraw((count) => count + 1)), [book]);
  if (!mix.length) return null;
  const rows = mix.map((item, index) => ({ item, index, entry: book.get(item.song_id) }));
  const missing = nothingPlays ? rows.length : rows.filter((row) => row.entry?.source === 'unavailable').length;
  // A song that can't play is nearly always one this browser was never handed: each browser, even
  // on the same computer, has to be given the music once. So it is one calm line and the one
  // button that fixes it, never an error per song.
  const said = cannotPlayWords(missing, rows.length, !!cloudOnly);
  const notHere = missing > 0 && (
    <div className="banner queue-sources" data-tone="info" data-all={missing === rows.length || undefined} role="status" data-testid={problemsOnly ? 'queue-sources' : undefined}>
      <Icon name={cloudOnly ? 'cloud' : 'folder'} />
      <p className="banner-text">
        <b>{said.title}</b>{' '}
        <span>{said.detail}</span>
      </p>
      <div className="banner-actions">
        {!cloudOnly ? <PageLink to="/library" className="button small">Connect music here</PageLink>
          : cloudOnly.upload ? <PageLink to={cloudOnly.upload} className="button small">Upload music</PageLink>
            : <PageLink to="/library" className="button small">See your library</PageLink>}
      </div>
    </div>
  );
  if (problemsOnly) return notHere || null;
  const count = (source: string) => rows.filter((row) => (row.entry?.source ?? 'pending') === source).length;
  const summary = [count('device') && `${count('device')} from this device`, count('hosted') && `${count('hosted')} from your cloud library`]
    .filter(Boolean).join(', ');
  return (
    <>
      {notHere}
      <details className="queue-sources queue-sources-list">
        <summary>
          <span id="queue-sources">Where each song plays from</span>
          {summary && <span className="soft"> · {summary}</span>}
        </summary>
        <ol data-testid="queue-sources">
          {rows.map(({ item, index, entry }) => (
            <li key={`${index}-${item.song_id}`} data-source={entry?.source ?? 'pending'}>
              <strong>{item.artist ? `${item.artist} - ${item.title}` : item.title}</strong>
              <span>{entry?.source === 'unavailable' ? 'Not in this browser' : sourceWords(entry)}</span>
            </li>
          ))}
        </ol>
      </details>
    </>
  );
}
