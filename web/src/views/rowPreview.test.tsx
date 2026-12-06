import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { audioOwner } from '../audio/focus';
import { setFlags } from '../flags';
import { PreviewButton, previewFragment, RowPreviewProvider, type PreviewSource } from './rowPreview';

// library.row_preview (T-20261125-2dad): Play over a row's cover plays a short stretch of the song,
// takes the sound like every other preview, and is gone when the flag is off.

const played: string[] = [];
class FakeAudio {
  src = '';
  preload = '';
  onended: (() => void) | null = null;
  onpause: (() => void) | null = null;
  onerror: (() => void) | null = null;
  play() { played.push(this.src); return Promise.resolve(); }
  pause() { /* nothing playing in a test */ }
}
beforeEach(() => { vi.stubGlobal('Audio', FakeAudio); });

afterEach(() => { played.length = 0; setFlags(null); });

const row = (source: PreviewSource | null) => render(
  <RowPreviewProvider source={source}><PreviewButton songId={7} duration={200} name="Ocean by Ella Vos" /></RowPreviewProvider>,
);

describe('a row preview', () => {
  it('plays from a third of the way in for fifteen seconds', () => {
    expect(previewFragment(200)).toBe('#t=70.0,85.0');
    expect(previewFragment(20)).toBe('#t=5.0,20.0');
    expect(previewFragment(10)).toBe('#t=0.0,15.0');
  });

  it('takes the sound, plays its own stretch, and gives it back when stopped', async () => {
    row(async (id) => `/api/songs/${id}/audio`);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview Ocean by Ella Vos' })); });
    await waitFor(() => expect(played).toEqual(['/api/songs/7/audio#t=70.0,85.0']));
    expect(audioOwner()?.id).toBe('library-row-preview');
    fireEvent.click(screen.getByRole('button', { name: 'Stop the preview of Ocean by Ella Vos' }));
    expect(audioOwner()).toBeNull();
  });

  it('is not drawn without a source or with the flag off', () => {
    const { unmount } = row(null);
    expect(screen.queryByRole('button')).toBeNull();
    unmount();
    setFlags({ 'library.row_preview': false });
    row(async () => 'x');
    expect(screen.queryByRole('button')).toBeNull();
  });
});
