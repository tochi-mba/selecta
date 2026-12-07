import { describe, expect, it } from 'vitest';
import { careFor, safeCoverUrl } from './care';

describe('the big screen left on for days (T-20261125-1b96)', () => {
  it('changes nothing without rooms.screen_care', () => {
    expect(careFor(null, false, 10_000_000, 0)).toEqual({ care: false, rest: false });
    expect(careFor({ care: false }, false, 10_000_000, 0)).toEqual({ care: false, rest: false });
  });

  it('keeps the margin and dims only after the quiet stretch', () => {
    const screen = { care: true, dim_after_s: 600 };
    expect(careFor(screen, false, 599_000, 0)).toEqual({ care: true, rest: false });
    expect(careFor(screen, false, 600_000, 0)).toEqual({ care: true, rest: true });
    // a song playing brings it straight back
    expect(careFor(screen, true, 900_000, 0)).toEqual({ care: true, rest: false });
  });

  it('never dims sooner than a minute, whatever the server says', () => {
    expect(careFor({ care: true, dim_after_s: 1 }, false, 30_000, 0).rest).toBe(false);
  });
});

describe('the cover on the big screen (T-20261125-2eb8)', () => {
  it('draws only our own catalogue images', () => {
    expect(safeCoverUrl('/api/catalog/art/abc-123/500')).toBe('/api/catalog/art/abc-123/500');
    expect(safeCoverUrl('https://example.com/a.jpg')).toBeNull();
    expect(safeCoverUrl('/api/catalog/art/abc/99')).toBeNull();
    expect(safeCoverUrl('javascript:alert(1)')).toBeNull();
    expect(safeCoverUrl(null)).toBeNull();
  });
});
