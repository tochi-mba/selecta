import { flagOn } from '../flags';

// A song's title and artist without a ripped file's clutter (`library.clean_titles`). The same
// rules as the server's `catalogue_link.clean_names`, so a device import, an upload and Lucy's
// words name a song alike.

/** A leading track number ("015. ", "01 - ", "04_"), never a numeric artist like "21 Savage". */
const LEADING_TRACK = /^(?:\d{1,3}(?:\.\s*|_\s*|\)\s*|\s+[-–]\s+))+/;
const DASHES = [' - ', ' – ', ' — '];
const BARE_NUMBER = /^\d{1,4}$/;
const UNKNOWN_ARTIST = 'Unknown artist';
/** What may follow an artist's name at the start of a title that still names the artist:
 * "Coolio, L.V. - Gangsta's Paradise" by Coolio. */
const MORE_ARTISTS = /^(?:$|\s*[,&/+]|\s+(?:x|and|feat\.?|ft\.?|featuring|with|vs\.?)\s)/i;
/** Words kept in capitals inside a title that was all capitals. */
const ACRONYMS = new Set(['DJ', 'MC', 'UK', 'US', 'USA', 'TV', 'LA', 'NYC', 'OG', 'EP', 'LP', 'II', 'III', 'IV', 'VI', 'VII', 'VIII', 'IX', 'XI', 'XTC', 'DND', 'R&B']);
const CAPITAL_AFTER = '-(/."[';
const EDGE_PUNCTUATION = /^[.,()[\]!?'"]+|[.,()[\]!?'"]+$/g;

const isLetter = (ch: string) => ch.toLowerCase() !== ch.toUpperCase();

function cleanLeadingTrack(value: string): string {
  const cleaned = value.trim().replace(LEADING_TRACK, '').trim();
  return cleaned || value.trim();
}

/** "WHAT DO I KNOW" is "What Do I Know"; a value with any small letter is left as it is, and so
 * is a short one-word acronym ("DND", "XTC"). */
function titleCase(value: string): string {
  const letters = [...value].filter(isLetter);
  if (!letters.length || letters.some((ch) => ch === ch.toLowerCase())) return value;
  if (!value.trim().includes(' ') && letters.length >= 2 && letters.length <= 4) return value;
  return value.split(' ').map((word) => {
    if (ACRONYMS.has(word.replace(EDGE_PUNCTUATION, ''))) return word;
    let capital = true;
    let out = '';
    for (const ch of word.toLowerCase()) {
      out += capital && isLetter(ch) ? ch.toUpperCase() : ch;
      if (isLetter(ch)) capital = false;
      else if (CAPITAL_AFTER.includes(ch)) capital = true;
    }
    return out;
  }).join(' ');
}

/** Whether the part of a title before its dash names the song's artist. */
function namesArtist(head: string, artist: string): boolean {
  const said = head.trim().toLowerCase();
  const name = artist.trim().toLowerCase();
  return !!name && said.startsWith(name) && MORE_ARTISTS.test(said.slice(name.length));
}

/** A leading track number goes from both ("34. ", "42 - ", "04_"), keeping "21 Savage"; "Artist -
 * Title" is split when it starts with the artist, or when the artist is only a number; all
 * capitals become title case, leaving a short acronym ("DND") alone. */
export function cleanNames(title: string, artist: string): { title: string; artist: string } {
  const originalTitle = (title ?? '').trim();
  const originalArtist = (artist ?? '').trim();
  let cleanTitle = cleanLeadingTrack(originalTitle);
  let cleanArtist = originalArtist ? cleanLeadingTrack(originalArtist) : originalArtist;
  for (const sep of DASHES) {
    const at = cleanTitle.indexOf(sep);
    if (at < 0) continue;
    const head = cleanTitle.slice(0, at);
    const rest = cleanTitle.slice(at + sep.length).trim();
    if (!head.trim() || !rest) continue;
    if (BARE_NUMBER.test(cleanArtist) || !cleanArtist || cleanArtist === UNKNOWN_ARTIST) {
      cleanArtist = cleanLeadingTrack(head);
      cleanTitle = rest;
    } else if (namesArtist(head, cleanArtist)) cleanTitle = rest;
    break;
  }
  return { title: titleCase(cleanTitle) || originalTitle, artist: titleCase(cleanArtist) || originalArtist };
}

/** `cleanNames` while `library.clean_titles` is on; the words as they came while it is off. */
export function shownNames(title: string, artist: string): { title: string; artist: string } {
  return flagOn('library.clean_titles') ? cleanNames(title, artist) : { title, artist };
}
