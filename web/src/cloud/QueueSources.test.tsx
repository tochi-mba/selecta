import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { makeSourceBook } from '../media';
import { NOT_IN_CLOUD_LIBRARY } from './cloudShellMedia';
import { cannotPlayWords, QueueSources } from './QueueSources';

// Listen's banner for songs that cannot play. An account with music on its devices is told this
// browser needs the folder; an account with no music on its devices plays from its cloud library
// alone, so it is never told about a browser, a folder or Connect music.

const mix = [
  { song_id: 1, artist: 'Rex', title: 'One' },
  { song_id: 2, artist: 'Rex', title: 'Two' },
];

describe('the words for songs that cannot play', () => {
  it('name the browser and the folder for music kept on devices', () => {
    expect(cannotPlayWords(2, 2, false)).toEqual({ title: 'This browser hasn’t been given this mix’s music yet.', detail: 'Each browser needs your music folder once.' });
    expect(cannotPlayWords(1, 2, false).title).toBe('This browser hasn’t been given 1 of these 2 songs yet.');
  });

  it('name only the cloud library for an account with no music on its devices', () => {
    for (const words of [cannotPlayWords(2, 2, true), cannotPlayWords(1, 2, true)]) {
      expect(`${words.title} ${words.detail}`).not.toMatch(/browser|folder|device|Connect music/i);
      expect(words.title).toContain('your cloud library');
    }
    expect(cannotPlayWords(1, 2, true).title).toBe('1 of these 2 songs can’t be played from your cloud library right now.');
  });
});

describe('QueueSources', () => {
  it('music on devices: one calm line and Connect music here', () => {
    const book = makeSourceBook();
    book.set(1, { source: 'device' });
    book.set(2, { source: 'unavailable', reason: 'This song is not on this device right now.' });
    render(<QueueSources mix={mix} book={book} problemsOnly />);
    expect(screen.getByTestId('queue-sources')).toHaveTextContent('This browser hasn’t been given 1 of these 2 songs yet.');
    expect(screen.getByRole('link', { name: 'Connect music here' })).toHaveAttribute('href', '/library');
  });

  it('no music on devices: the cloud library, and Upload music where the account can upload', () => {
    const book = makeSourceBook();
    book.set(1, { source: 'hosted' });
    book.set(2, { source: 'unavailable', reason: NOT_IN_CLOUD_LIBRARY });
    const { container, unmount } = render(<QueueSources mix={mix} book={book} problemsOnly cloudOnly={{ upload: '/upload' }} />);
    const banner = screen.getByTestId('queue-sources');
    expect(banner).toHaveTextContent('1 of these 2 songs can’t be played from your cloud library right now.');
    expect(container.textContent).not.toMatch(/this browser|music folder|Connect music/i);
    expect(screen.getByRole('link', { name: 'Upload music' })).toHaveAttribute('href', '/upload');
    unmount();
    // an account that cannot upload is sent to its Library, never to a page it does not have
    render(<QueueSources mix={mix} book={book} problemsOnly cloudOnly={{ upload: null }} />);
    expect(screen.queryByRole('link', { name: 'Upload music' })).toBeNull();
    expect(screen.getByRole('link', { name: 'See your library' })).toHaveAttribute('href', '/library');
  });

  it('nothing left to play, with no music on devices, is said of the whole mix', () => {
    const book = makeSourceBook();
    render(<QueueSources mix={mix} book={book} problemsOnly nothingPlays cloudOnly={{ upload: '/upload' }} />);
    expect(screen.getByTestId('queue-sources')).toHaveTextContent('This mix’s songs can’t be played from your cloud library right now.');
  });

  it('says nothing while every song plays', () => {
    const book = makeSourceBook();
    book.set(1, { source: 'hosted' });
    book.set(2, { source: 'hosted' });
    const { container } = render(<QueueSources mix={mix} book={book} problemsOnly cloudOnly={{ upload: '/upload' }} />);
    expect(container.textContent).toBe('');
  });
});
