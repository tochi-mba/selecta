// The recap's name (T-20261125-6260). The server says each recap in words, its first line
// "<room>: tonight in numbers", or "<room>: the party in numbers" for a room that ran wholly in
// daylight hours (src/selecta/roomsocial/recap.py `title`). Every page names it from that line.

export const NIGHT_TITLE = 'Tonight in numbers';
export const DAY_TITLE = 'The party in numbers';

export function recapTitle(lines: readonly string[]): string {
  return (lines[0] ?? '').toLowerCase().endsWith(': the party in numbers') ? DAY_TITLE : NIGHT_TITLE;
}
