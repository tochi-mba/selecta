import { describe, expect, it } from 'vitest';
import { DAY_TITLE, NIGHT_TITLE, recapTitle } from './recapTitle';

describe('the recap is named for when the room ran (T-20261125-6260)', () => {
  it('calls a daytime room the party in numbers', () => {
    expect(recapTitle(['Lunch: the party in numbers', '2 hours, 5 guests'])).toBe(DAY_TITLE);
  });
  it('keeps tonight in numbers for every other room, and for an older recap', () => {
    expect(recapTitle(['Late: tonight in numbers'])).toBe(NIGHT_TITLE);
    expect(recapTitle([])).toBe(NIGHT_TITLE);
  });
});
