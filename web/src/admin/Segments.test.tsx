import { describe, expect, it } from 'vitest';
import { segmentWords } from './Segments';

describe('admin.segments', () => {
  it('says what a segment holds', () => {
    expect(segmentWords({ kind: 'list', workspace_ids: ['a', 'b'], unmatched: 1 })).toBe('A list of 2 accounts (1 named matched no account)');
    expect(segmentWords({ kind: 'filter', plan: 'free', hosted: true })).toBe('Accounts on Free, with a cloud library');
  });
});
