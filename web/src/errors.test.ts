import { describe, expect, it } from 'vitest';
import { errorText, isAbort, isQuota } from './errors';

describe('errors', () => {
  it('reads the words of anything a catch can receive', () => {
    expect(errorText(new Error('no room'))).toBe('no room');
    expect(errorText(new DOMException('stopped', 'AbortError'))).toBe('stopped');
    expect(errorText({ message: 'shaped like one' })).toBe('shaped like one');
    expect(errorText('a thrown string')).toBe('a thrown string');
    expect(errorText(undefined) || 'fallback').toBe('fallback');
    expect(errorText(null)).toBe('');
    expect(errorText(42)).toBe('42');
  });

  it('tells a stop and a full disk from other failures', () => {
    expect(isAbort(new DOMException('x', 'AbortError'))).toBe(true);
    expect(isAbort(new Error('x'))).toBe(false);
    expect(isAbort('AbortError')).toBe(false);
    expect(isQuota(new DOMException('x', 'QuotaExceededError'))).toBe(true);
    expect(isQuota(null)).toBe(false);
  });
});
