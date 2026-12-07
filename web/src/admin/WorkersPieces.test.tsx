// The Workers page's newer pieces (T-20261126-9d4d): the derived-files collector and alert mail,
// each with what it means and what to do.
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { alertMailPiece, collectorPiece } from './WorkersPage';

const text = (node: React.ReactNode) => render(<div>{node}</div>).container.textContent ?? '';

describe('Around the workers', () => {
  it('says the collector has not run, only counted, or what it removed', () => {
    expect(text(collectorPiece({ ran: false }).badge)).toBe('Not run yet');
    const dry = collectorPiece({ ran: true, at: 1000, dry_run: true, deleted: 4, deleted_bytes: 2_000_000, playback_expired: 1, playback_bytes: 1_000_000, failed: 0, kept_unknown: 2 });
    expect(text(dry.badge)).toBe('Counting only');
    expect(text(dry.means)).toMatch(/would have removed 4 leftover files .* and 1 idle playback files .*2 files in folders it does not know were kept\. Nothing was removed/);
    const ran = collectorPiece({ ran: true, at: 1000, dry_run: false, deleted: 3, deleted_bytes: 0, playback_expired: 0, playback_bytes: 0, failed: 1, kept_unknown: 0 });
    expect(text(ran.badge)).toBe('Ran');
    expect(text(ran.means)).toContain('1 could not be removed');
  });

  it('says whether operator alerts reach anyone by email', () => {
    expect(text(alertMailPiece({ configured: true, setting: 'SELECTA_ALERT_EMAIL' }).badge)).toBe('Set up');
    expect(text(alertMailPiece({ configured: false, setting: 'SELECTA_ALERT_EMAIL' }).todo)).toContain('SELECTA_ALERT_EMAIL');
    expect(text(alertMailPiece({ configured: null, setting: 'SELECTA_ALERT_EMAIL' }).badge)).toBe('Not reported');
  });
});
