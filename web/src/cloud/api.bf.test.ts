import { describe, expect, it } from 'vitest';
import { pageShown } from './api';

const account = (features: Record<string, boolean>) => ({ features });

describe('browser-first Cloud page gates', () => {
  it('keeps the Library visible when hosted uploads are revoked', () => {
    const noHostedWrites = account({ 'cloud.uploads': false, 'cloud.stored_media': true });
    expect(pageShown(noHostedWrites, 'uploads')).toBe(false);
    expect(pageShown(noHostedWrites, 'library')).toBe(true);
  });

  it('hides the Library only when its read surface itself is switched off', () => {
    expect(pageShown(account({ 'cloud.stored_media': false }), 'library')).toBe(false);
  });
});
