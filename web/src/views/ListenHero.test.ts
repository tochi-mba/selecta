import { describe, expect, it } from 'vitest';
import { pictureOf } from './ListenHero';

// The outgoing title's copy fades out over the page while the new song's title is already there.
// It is only a picture: never a second h1, which the heading outline, screen readers and every
// lookup of the page's title would find next to the real one.

describe('the leaving copies on Listen', () => {
  it('copies the title as a plain block with its look and words, not as a heading', () => {
    const title = document.createElement('h1');
    title.className = 'display track-title';
    title.dir = 'auto';
    title.style.fontSize = '40px';
    title.innerHTML = '<span class="song-motif"></span>Morning Light';

    const copy = pictureOf(title);

    expect(copy.tagName).toBe('DIV');
    expect(copy.className).toBe('display track-title');
    expect(copy.getAttribute('dir')).toBe('auto');
    expect(copy.style.fontSize).toBe('40px');
    expect(copy.querySelector('.song-motif')).not.toBeNull();
    expect(copy.textContent).toBe('Morning Light');
    expect(title.textContent).toBe('Morning Light');
  });

  it('copies the cover and the artist as they are', () => {
    const artist = document.createElement('p');
    artist.className = 'artist';
    artist.textContent = 'Someone';

    const copy = pictureOf(artist);

    expect(copy).not.toBe(artist);
    expect(copy.tagName).toBe('P');
    expect(copy.textContent).toBe('Someone');
  });
});
