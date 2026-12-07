import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { allowanceWords } from './hosted/hostedWords';
import { downloadOriginal, exportLine, StoredExports } from './StoredExports';

describe('cloud.library_downloads', () => {
  it('lists the finished mix files with a download link each', async () => {
    const cloud = vi.fn(async () => ({ exports: [
      { id: 'e2', created_at: 1_764_000_000, size_bytes: 142_000_000, seconds: 3734, expires_at: 1_766_600_000, url: 'https://files.example/e2' },
      { id: 'e1', created_at: 1_763_000_000, size_bytes: null, seconds: null, expires_at: null, url: null },
    ] }));
    render(<StoredExports cloud={cloud as never} />);
    expect(await screen.findByRole('heading', { name: 'Mix files you made' })).toBeTruthy();
    expect(cloud).toHaveBeenCalledWith('/stored/exports');
    expect(screen.getByRole('link', { name: 'Download mix file 2' }).getAttribute('href')).toBe('https://files.example/e2');
    expect(screen.getByText('Its file could not be found.')).toBeTruthy();
  });

  it('draws nothing when there are none or the list cannot be read', async () => {
    const failing = vi.fn(async () => { throw new Error('503'); });
    const { container } = render(<StoredExports cloud={failing as never} />);
    await Promise.resolve();
    expect(container.textContent).toBe('');
  });

  it('says an export in one line', () => {
    expect(exportLine({ id: 'e', created_at: 1_764_000_000, size_bytes: 142_000_000, seconds: 3734, expires_at: null, url: null })).toMatch(/^1:02:14, 142\.0 MB, made /);
  });

  it('downloads an original through its signed link', async () => {
    const cloud = vi.fn(async () => ({ url: 'https://files.example/song.flac' }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    await downloadOriginal(cloud as never, 'asset 1');
    expect(cloud).toHaveBeenCalledWith('/assets/asset%201/playback-url?download=true');
    expect(click).toHaveBeenCalledTimes(1);
  });

  it('says a used analysis allowance with when it resets', () => {
    expect(allowanceWords({ kind: 'analysis', limit: 50, used: 50, resets_at: 1, why: 'Today’s 50 song analyses are used.' }, () => 'Resets Tue 00:00'))
      .toBe('Today’s 50 song analyses are used. Resets Tue 00:00.');
  });
});
