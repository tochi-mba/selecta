import { afterEach, describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import { displayNames } from './importer';
import { cleanNames, shownNames } from './songNames';

// The same cases as tests/test_clean_titles.py: one cleaner, the same rules in both halves.
const CASES: [[string, string], [string, string]][] = [
  [['42 - Rihanna - S&M', ''], ['S&M', 'Rihanna']],
  [['Rihanna - S&M', '42'], ['S&M', 'Rihanna']],
  [['42 - Rihanna - S&M', 'Unknown artist'], ['S&M', 'Rihanna']],
  [['34. Coolio, L.V. - Gangsta\'s Paradise (feat. L.V.)', 'Coolio, L.V.'], ['Gangsta\'s Paradise (feat. L.V.)', 'Coolio, L.V.']],
  [['34. Coolio, L.V. - Gangsta\'s Paradise (feat. L.V.)', 'Coolio'], ['Gangsta\'s Paradise (feat. L.V.)', 'Coolio']],
  [['WHAT DO I KNOW', 'JOSHUA BARAKA'], ['What Do I Know', 'Joshua Baraka']],
  [['JOSHUA BARAKA - WHAT DO I KNOW', 'Unknown artist'], ['What Do I Know', 'Joshua Baraka']],
  [['04_Ye', 'Burna Boy'], ['Ye', 'Burna Boy']],
  [['Glass', '21 Savage'], ['Glass', '21 Savage']],
  [['21 Questions', '50 Cent'], ['21 Questions', '50 Cent']],
  [['Making Plans for Nigel', 'XTC'], ['Making Plans for Nigel', 'XTC']],
  [['Song', 'DND'], ['Song', 'DND']],
  [['DON\'T STOP (DJ MIX)', 'AC/DC'], ['Don\'t Stop (DJ Mix)', 'AC/DC']],
  [['1999', 'Prince'], ['1999', 'Prince']],
  [['Tiesto Anthem - Remix', 'Tiesto'], ['Tiesto Anthem - Remix', 'Tiesto']],
  [['Other Artist - Song', 'Tiesto'], ['Other Artist - Song', 'Tiesto']],
];

afterEach(() => setFlags(null));

describe('cleanNames', () => {
  it.each(CASES)('%j reads %j', ([title, artist], [wantTitle, wantArtist]) => {
    expect(cleanNames(title, artist)).toEqual({ title: wantTitle, artist: wantArtist });
  });

  it('cleans an import and leaves the tags as they were with library.clean_titles off', () => {
    expect(displayNames({ title: 'WHAT DO I KNOW', artist: 'JOSHUA BARAKA' }, 'x.mp3')).toEqual({ title: 'What Do I Know', artist: 'Joshua Baraka' });
    setFlags({ 'library.clean_titles': false });
    expect(displayNames({ title: 'WHAT DO I KNOW', artist: 'JOSHUA BARAKA' }, 'x.mp3')).toEqual({ title: 'WHAT DO I KNOW', artist: 'JOSHUA BARAKA' });
    expect(shownNames('42 - Rihanna - S&M', '')).toEqual({ title: '42 - Rihanna - S&M', artist: '' });
  });
});
