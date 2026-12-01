// Display metadata from the member's own audio files, read on this device only (ADR-0458).
// Covers the tag formats the importer actually meets: ID3v2.2/2.3/2.4 and ID3v1 (mp3),
// VORBIS_COMMENT (flac), and ilst atoms (m4a/mp4/aac). Anything unreadable is simply absent,
// and the importer falls back to its filename heuristic. Nothing here leaves the browser.

/** The tag reader's version, kept on each song this browser registers (`StoredSong.tagsRead`): 2
 * reads genre and year as well as the names, so a song read by an older one is read again once
 * (`tagFill`). */
export const TAGS_READ = 2;

export type FileTags = { title?: string; artist?: string; album?: string; genre?: string; year?: number };

/** The text fields read straight from a tag, before genre and year are tidied (`finish`). */
type RawTags = { title?: string; artist?: string; album?: string; genre?: string[]; year?: string };
type TextField = 'title' | 'artist' | 'album';

const read = async (file: File, start: number, end: number): Promise<Uint8Array> =>
  new Uint8Array(await file.slice(start, Math.min(end, file.size)).arrayBuffer());

const ascii = (bytes: Uint8Array, start: number, length: number): string =>
  String.fromCharCode(...bytes.subarray(start, start + length));

function decode(bytes: Uint8Array, label: string): string {
  try {
    return new TextDecoder(label).decode(bytes);
  } catch {
    return '';
  }
}

/** Tag text arrives padded, BOM-ed or null-terminated; a cleaned empty string is no tag. */
function clean(text: string): string | undefined {
  const value = text.replace(/\0/g, '').replace(/^﻿/, '').trim();
  return value || undefined;
}

function u32be(bytes: Uint8Array, at: number): number {
  return bytes[at] * 0x1000000 + (bytes[at + 1] << 16) + (bytes[at + 2] << 8) + bytes[at + 3];
}

function u32le(bytes: Uint8Array, at: number): number {
  return bytes[at] + (bytes[at + 1] << 8) + (bytes[at + 2] << 16) + bytes[at + 3] * 0x1000000;
}

function syncsafe(bytes: Uint8Array, at: number): number {
  return ((bytes[at] & 0x7f) << 21) | ((bytes[at + 1] & 0x7f) << 14) | ((bytes[at + 2] & 0x7f) << 7) | (bytes[at + 3] & 0x7f);
}

// ---------- genre and year ----------

/** The ID3v1 genre list (0-79) with Winamp's additions (80-147), which ID3v2 TCON "(n)" and the
 * MP4 `gnre` atom (n + 1) refer to by number. */
export const ID3_GENRES: readonly string[] = [
  'Blues', 'Classic Rock', 'Country', 'Dance', 'Disco', 'Funk', 'Grunge', 'Hip-Hop', 'Jazz', 'Metal',
  'New Age', 'Oldies', 'Other', 'Pop', 'R&B', 'Rap', 'Reggae', 'Rock', 'Techno', 'Industrial',
  'Alternative', 'Ska', 'Death Metal', 'Pranks', 'Soundtrack', 'Euro-Techno', 'Ambient', 'Trip-Hop', 'Vocal', 'Jazz+Funk',
  'Fusion', 'Trance', 'Classical', 'Instrumental', 'Acid', 'House', 'Game', 'Sound Clip', 'Gospel', 'Noise',
  'Alternative Rock', 'Bass', 'Soul', 'Punk', 'Space', 'Meditative', 'Instrumental Pop', 'Instrumental Rock', 'Ethnic', 'Gothic',
  'Darkwave', 'Techno-Industrial', 'Electronic', 'Pop-Folk', 'Eurodance', 'Dream', 'Southern Rock', 'Comedy', 'Cult', 'Gangsta',
  'Top 40', 'Christian Rap', 'Pop/Funk', 'Jungle', 'Native American', 'Cabaret', 'New Wave', 'Psychedelic', 'Rave', 'Showtunes',
  'Trailer', 'Lo-Fi', 'Tribal', 'Acid Punk', 'Acid Jazz', 'Polka', 'Retro', 'Musical', 'Rock & Roll', 'Hard Rock',
  'Folk', 'Folk-Rock', 'National Folk', 'Swing', 'Fast Fusion', 'Bebop', 'Latin', 'Revival', 'Celtic', 'Bluegrass',
  'Avantgarde', 'Gothic Rock', 'Progressive Rock', 'Psychedelic Rock', 'Symphonic Rock', 'Slow Rock', 'Big Band', 'Chorus', 'Easy Listening', 'Acoustic',
  'Humour', 'Speech', 'Chanson', 'Opera', 'Chamber Music', 'Sonata', 'Symphony', 'Booty Bass', 'Primus', 'Porn Groove',
  'Satire', 'Slow Jam', 'Club', 'Tango', 'Samba', 'Folklore', 'Ballad', 'Power Ballad', 'Rhythmic Soul', 'Freestyle',
  'Duet', 'Punk Rock', 'Drum Solo', 'A Cappella', 'Euro-House', 'Dancehall', 'Goa', 'Drum & Bass', 'Club-House', 'Hardcore',
  'Terror', 'Indie', 'Britpop', 'Afro-Punk', 'Polsk Punk', 'Beat', 'Christian Gangsta Rap', 'Heavy Metal', 'Black Metal', 'Crossover',
  'Contemporary Christian', 'Christian Rock', 'Merengue', 'Salsa', 'Thrash Metal', 'Anime', 'J-Pop', 'Synthpop',
];

const GENRE_REF = /^\((\d{1,3}|RX|CR)\)/;

/** One genre value as people read it: ID3's "(17)", "(17)Rock", "17", "(RX)" and "((text"
 * forms become names; anything else is kept as written. */
function genreNames(value: string): string[] {
  const text = value.replace(/^﻿/, '').trim();
  if (!text) return [];
  if (/^\d{1,3}$/.test(text)) return ID3_GENRES[Number(text)] ? [ID3_GENRES[Number(text)]] : [];
  if (text.startsWith('((')) return [text.slice(1)];
  const refs: string[] = [];
  let rest = text;
  for (let match = GENRE_REF.exec(rest); match; match = GENRE_REF.exec(rest)) {
    const ref = match[1];
    const named = ref === 'RX' ? 'Remix' : ref === 'CR' ? 'Cover' : ID3_GENRES[Number(ref)];
    if (named) refs.push(named);
    rest = rest.slice(match[0].length);
  }
  // "(17)Rock": the words refine the number, so the words are the genre
  return rest.trim() ? [rest.trim()] : refs;
}

/** The genre values as one tag: names, each once, at most 128 characters (the library's limit). */
export function genreOf(values: string[] | undefined): string | undefined {
  const names = [...new Set((values ?? []).flatMap(genreNames))];
  const joined = names.join('; ');
  return joined ? joined.slice(0, 128).trim() : undefined;
}

/** A release year from "2014", "2014-05-01" or "2014-05-01T07:00:00Z"; none outside 1900-2100. */
export function yearOf(text: string | undefined): number | undefined {
  const found = /(?:^|\D)(\d{4})(?:\D|$)/.exec(text ?? '');
  const year = found ? Number(found[1]) : NaN;
  return year >= 1900 && year <= 2100 ? year : undefined;
}

/** Raw fields as `FileTags`, or null when the tag said nothing useful. */
function finish(raw: RawTags): FileTags | null {
  const tags: FileTags = {
    ...(raw.title ? { title: raw.title } : {}),
    ...(raw.artist ? { artist: raw.artist } : {}),
    ...(raw.album ? { album: raw.album } : {}),
  };
  const genre = genreOf(raw.genre);
  const year = yearOf(raw.year);
  if (genre) tags.genre = genre;
  if (year) tags.year = year;
  return Object.keys(tags).length ? tags : null;
}

// ---------- ID3v2 ----------

const ID3_FRAMES: Record<string, TextField> = {
  TIT2: 'title', TPE1: 'artist', TALB: 'album', // v2.3 / v2.4
  TT2: 'title', TP1: 'artist', TAL: 'album', // v2.2
};
const ID3_GENRE = new Set(['TCON', 'TCO']);
/** The recording year (v2.4 TDRC, v2.3 TYER, v2.2 TYE) wins over the original release's. */
const ID3_YEAR: Record<string, number> = { TDRC: 2, TYER: 2, TYE: 2, TDOR: 1, TORY: 1 };

/** ID3v2 text-frame payload: an encoding byte, then the text in that encoding. */
function id3Text(payload: Uint8Array): string | undefined {
  if (!payload.length) return undefined;
  const body = payload.subarray(1);
  switch (payload[0]) {
    case 0: return clean(decode(body, 'windows-1252'));
    case 1: return clean(decode(body, 'utf-16'));
    case 2: return clean(decode(body, 'utf-16be'));
    case 3: return clean(decode(body, 'utf-8'));
    default: return undefined;
  }
}

/** ID3v2 text-frame values: v2.4 keeps several in one frame, separated by nulls. */
function id3Values(payload: Uint8Array): string[] {
  if (!payload.length) return [];
  const label = ['windows-1252', 'utf-16', 'utf-16be', 'utf-8'][payload[0]];
  if (!label) return [];
  return decode(payload.subarray(1), label).split('\0').map((one) => clean(one)).filter((one): one is string => !!one);
}

/** Undo tag-wide unsynchronisation (FF 00 -> FF) where the header says it was applied. */
function resync(bytes: Uint8Array): Uint8Array {
  const out = new Uint8Array(bytes.length);
  let length = 0;
  for (let i = 0; i < bytes.length; i++) {
    out[length++] = bytes[i];
    if (bytes[i] === 0xff && bytes[i + 1] === 0x00) i++;
  }
  return out.subarray(0, length);
}

async function readId3v2(file: File, header: Uint8Array): Promise<FileTags | null> {
  const major = header[3];
  if (major < 2 || major > 4) return null;
  const size = syncsafe(header, 6);
  if (!size) return null;
  let tag = await read(file, 10, 10 + size);
  if (header[5] & 0x80) tag = resync(tag);
  let at = 0;
  if (major >= 3 && header[5] & 0x40) {
    // Skip the extended header: its size field counts differently per version, but both
    // versions store it first and include enough to step over.
    const extended = major === 4 ? syncsafe(tag, 0) : u32be(tag, 0) + 4;
    at += extended;
  }
  const idLength = major === 2 ? 3 : 4;
  const headLength = major === 2 ? 6 : 10;
  const tags: RawTags = {};
  let yearRank = 0;
  while (at + headLength <= tag.length) {
    const id = ascii(tag, at, idLength);
    if (!/^[A-Z0-9]+$/.test(id)) break; // padding or corruption: nothing further to read
    const frameSize = major === 2
      ? (tag[at + 3] << 16) | (tag[at + 4] << 8) | tag[at + 5]
      : major === 3 ? u32be(tag, at + 4) : syncsafe(tag, at + 4);
    if (frameSize <= 0 || at + headLength + frameSize > tag.length) break;
    const want = ID3_FRAMES[id];
    const genre = ID3_GENRE.has(id) && !tags.genre;
    const year = (ID3_YEAR[id] ?? 0) > yearRank;
    if ((want && !tags[want]) || genre || year) {
      let payload = tag.subarray(at + headLength, at + headLength + frameSize);
      // A v2.4 frame can be unsynchronised on its own.
      if (major === 4 && tag[at + 9] & 0x02) payload = resync(payload);
      if (want) tags[want] = id3Text(payload);
      else if (genre) tags.genre = id3Values(payload);
      else {
        const said = id3Text(payload);
        if (said) { tags.year = said; yearRank = ID3_YEAR[id]; }
      }
    }
    at += headLength + frameSize;
  }
  return finish(tags);
}

async function readId3v1(file: File): Promise<FileTags | null> {
  if (file.size < 128) return null;
  const tail = await read(file, file.size - 128, file.size);
  if (ascii(tail, 0, 3) !== 'TAG') return null;
  const field = (start: number, length = 30) => clean(decode(tail.subarray(start, start + length), 'windows-1252'));
  const genre = ID3_GENRES[tail[127]];
  return finish({ title: field(3), artist: field(33), album: field(63), year: field(93, 4), ...(genre ? { genre: [genre] } : {}) });
}

// ---------- FLAC ----------

const VORBIS_FIELDS: Record<string, TextField> = { TITLE: 'title', ARTIST: 'artist', ALBUM: 'album' };

function vorbisComment(block: Uint8Array): FileTags | null {
  let at = 4 + u32le(block, 0); // vendor string
  if (at + 4 > block.length) return null;
  const count = u32le(block, at);
  at += 4;
  const tags: RawTags = {};
  for (let i = 0; i < count && at + 4 <= block.length; i++) {
    const length = u32le(block, at);
    at += 4;
    if (at + length > block.length) break;
    const entry = decode(block.subarray(at, at + length), 'utf-8');
    at += length;
    const split = entry.indexOf('=');
    if (split < 1) continue;
    const key = entry.slice(0, split).toUpperCase();
    const value = clean(entry.slice(split + 1));
    const want = VORBIS_FIELDS[key];
    if (want && !tags[want]) tags[want] = value;
    else if (key === 'GENRE' && value) tags.genre = [...(tags.genre ?? []), value];
    else if ((key === 'DATE' || (key === 'YEAR' && !tags.year)) && value) tags.year = value;
  }
  return finish(tags);
}

async function readFlac(file: File): Promise<FileTags | null> {
  let at = 4;
  for (let blocks = 0; blocks < 64; blocks++) {
    const head = await read(file, at, at + 4);
    if (head.length < 4) return null;
    const type = head[0] & 0x7f;
    const length = (head[1] << 16) | (head[2] << 8) | head[3];
    if (type === 4) return vorbisComment(await read(file, at + 4, at + 4 + length));
    if (head[0] & 0x80) return null; // that was the last metadata block
    at += 4 + length;
  }
  return null;
}

// ---------- MP4 / M4A ----------

const ILST_ITEMS: Record<string, TextField> = { '©nam': 'title', '©ART': 'artist', '©alb': 'album' };

/** Walk one level of boxes inside `bytes`, calling `found` for each. */
function boxes(bytes: Uint8Array, from: number, to: number, found: (type: string, start: number, end: number) => void): void {
  let at = from;
  while (at + 8 <= to) {
    const size = u32be(bytes, at);
    const type = ascii(bytes, at + 4, 4);
    if (size < 8 || at + size > to) break;
    found(type, at + 8, at + size);
    at += size;
  }
}

function ilstTags(bytes: Uint8Array, from: number, to: number): RawTags {
  const tags: RawTags = {};
  boxes(bytes, from, to, (item, start, end) => {
    const want = ILST_ITEMS[item];
    boxes(bytes, start, end, (type, dataStart, dataEnd) => {
      // The data box: 4 bytes version+flags, 4 bytes locale, then the value.
      if (type !== 'data') return;
      const value = bytes.subarray(dataStart + 8, dataEnd);
      if (want) {
        if (!tags[want]) tags[want] = clean(decode(value, 'utf-8'));
      } else if (item === '©gen' && !tags.genre) {
        tags.genre = [decode(value, 'utf-8')];
      } else if (item === 'gnre' && !tags.genre && value.length >= 2) {
        // a 16-bit number: the ID3v1 genre plus one
        const named = ID3_GENRES[((value[0] << 8) | value[1]) - 1];
        if (named) tags.genre = [named];
      } else if (item === '©day' && !tags.year) {
        tags.year = clean(decode(value, 'utf-8'));
      }
    });
  });
  return tags;
}

/** The moov box's body, found by stepping over top-level box headers without reading the audio. */
async function readMoov(file: File): Promise<Uint8Array | null> {
  let at = 0;
  for (let hops = 0; hops < 64 && at + 8 <= file.size; hops++) {
    const head = await read(file, at, at + 16);
    if (head.length < 8) return null;
    let size: number = u32be(head, 0);
    const type = ascii(head, 4, 4);
    if (size === 0) size = file.size - at;
    else if (size === 1) {
      // 64-bit size: high word first; audio files never reach 2^53, so this stays exact.
      if (head.length < 16) return null;
      size = u32be(head, 8) * 0x100000000 + u32be(head, 12);
    }
    if (size < 8) return null;
    if (type === 'moov') {
      if (size > 32 * 1024 * 1024) return null; // not display metadata at that size
      return read(file, at + 8, at + size);
    }
    at += size;
  }
  return null;
}

/** Calls `visit` for each ilst found under moov/udta/meta until it returns true. */
function eachIlst(moov: Uint8Array, visit: (start: number, end: number) => boolean): void {
  let finished = false;
  boxes(moov, 0, moov.length, (child, start, end) => {
    if (child !== 'udta' || finished) return;
    boxes(moov, start, end, (grand, metaStart, metaEnd) => {
      if (grand !== 'meta' || finished) return;
      // meta is a full box: 4 bytes of version+flags before its children.
      boxes(moov, metaStart + 4, metaEnd, (great, ilstStart, ilstEnd) => {
        if (great !== 'ilst' || finished) return;
        finished = visit(ilstStart, ilstEnd);
      });
    });
  });
}

async function readM4a(file: File): Promise<FileTags | null> {
  // Top-level boxes are few (ftyp, free, mdat, moov); step through their headers without
  // reading the audio itself, then read just the moov box.
  const moov = await readMoov(file);
  if (!moov) return null;
  let tags: FileTags | null = null;
  eachIlst(moov, (start, end) => {
    tags = finish(ilstTags(moov, start, end));
    return tags !== null;
  });
  return tags;
}

// ---------- the embedded cover picture (ADR-0478, FL-0478-01) ----------

/** A picture found inside the file: its sniffed type and its bytes, exactly as stored. */
export type FilePicture = { mime: 'image/jpeg' | 'image/png' | 'image/webp'; bytes: Uint8Array };

/** Larger than any real cover; a picture past this is refused rather than decoded. */
export const MAX_PICTURE_BYTES = 15 * 1024 * 1024;
/** The front cover, in the picture-type table ID3 and FLAC share. */
const FRONT_COVER = 3;

/** The image type from the bytes themselves, never from a declared mime (which lies: "image/jpg"). */
function sniff(bytes: Uint8Array): FilePicture['mime'] | null {
  if (bytes.length < 12) return null;
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'image/jpeg';
  if (bytes[0] === 0x89 && ascii(bytes, 1, 3) === 'PNG') return 'image/png';
  if (ascii(bytes, 0, 4) === 'RIFF' && ascii(bytes, 8, 4) === 'WEBP') return 'image/webp';
  return null;
}

function picture(bytes: Uint8Array): FilePicture | null {
  if (!bytes.length || bytes.length > MAX_PICTURE_BYTES) return null;
  const mime = sniff(bytes);
  // a copy of just the picture, so the tag region it was cut from can be let go
  return mime ? { mime, bytes: bytes.slice() } : null;
}

/** Where a null-terminated string ends (the terminator's own length added), in an ID3 encoding. */
function afterTerminated(bytes: Uint8Array, from: number, encoding: number): number {
  if (encoding === 1 || encoding === 2) {
    for (let i = from; i + 1 < bytes.length; i += 2) if (bytes[i] === 0 && bytes[i + 1] === 0) return i + 2;
    return bytes.length;
  }
  const end = bytes.indexOf(0, from);
  return end < 0 ? bytes.length : end + 1;
}

/** APIC (v2.3, v2.4) or PIC (v2.2): the picture type and the image bytes. */
function id3Picture(payload: Uint8Array, major: number): { type: number; bytes: Uint8Array } | null {
  if (payload.length < 4) return null;
  const encoding = payload[0];
  if (encoding > 3) return null;
  let at: number;
  if (major === 2) at = 4; // a three-letter image format, not a mime
  else {
    const end = payload.indexOf(0, 1);
    if (end < 0) return null;
    at = end + 1;
  }
  if (at >= payload.length) return null;
  const type = payload[at];
  at = afterTerminated(payload, at + 1, encoding);
  return at < payload.length ? { type, bytes: payload.subarray(at) } : null;
}

async function id3v2Picture(file: File): Promise<FilePicture | null> {
  const header = await read(file, 0, 10);
  const major = header[3];
  if (header.length < 10 || major < 2 || major > 4) return null;
  const size = syncsafe(header, 6);
  if (!size || size > 2 * MAX_PICTURE_BYTES) return null;
  let tag = await read(file, 10, 10 + size);
  if (header[5] & 0x80) tag = resync(tag);
  let at = 0;
  if (major >= 3 && header[5] & 0x40) at += major === 4 ? syncsafe(tag, 0) : u32be(tag, 0) + 4;
  const idLength = major === 2 ? 3 : 4;
  const headLength = major === 2 ? 6 : 10;
  let first: FilePicture | null = null;
  while (at + headLength <= tag.length) {
    const id = ascii(tag, at, idLength);
    if (!/^[A-Z0-9]+$/.test(id)) break;
    const frameSize = major === 2
      ? (tag[at + 3] << 16) | (tag[at + 4] << 8) | tag[at + 5]
      : major === 3 ? u32be(tag, at + 4) : syncsafe(tag, at + 4);
    if (frameSize <= 0 || at + headLength + frameSize > tag.length) break;
    if (id === (major === 2 ? 'PIC' : 'APIC')) {
      let payload = tag.subarray(at + headLength, at + headLength + frameSize);
      const flags = major === 2 ? 0 : tag[at + 9];
      // compressed or encrypted frames are left alone; grouping and length fields are stepped over
      const unreadable = major === 3 ? flags & 0xc0 : major === 4 ? flags & 0x0c : 0;
      if (!unreadable) {
        if (major === 3 && flags & 0x20) payload = payload.subarray(1);
        if (major === 4 && flags & 0x40) payload = payload.subarray(1);
        if (major === 4 && flags & 0x01) payload = payload.subarray(4);
        if (major === 4 && flags & 0x02) payload = resync(payload);
        const found = id3Picture(payload, major);
        const usable = found ? picture(found.bytes) : null;
        if (usable && found?.type === FRONT_COVER) return usable;
        first ??= usable;
      }
    }
    at += headLength + frameSize;
  }
  return first;
}

/** A FLAC PICTURE block: type, mime, description, four sizes, then the data. */
function flacPicture(block: Uint8Array): FilePicture | null {
  if (block.length < 32) return null;
  let at = 4;
  at += 4 + u32be(block, at); // mime
  if (at + 4 > block.length) return null;
  at += 4 + u32be(block, at); // description
  at += 16; // width, height, depth, colours
  if (at + 4 > block.length) return null;
  const length = u32be(block, at);
  at += 4;
  if (at + length > block.length) return null;
  return picture(block.subarray(at, at + length));
}

async function flacPictureOf(file: File): Promise<FilePicture | null> {
  let at = 4;
  let first: { at: number; length: number } | null = null;
  for (let blocks = 0; blocks < 64; blocks++) {
    const head = await read(file, at, at + 8);
    if (head.length < 4) break;
    const length = (head[1] << 16) | (head[2] << 8) | head[3];
    if ((head[0] & 0x7f) === 6 && head.length >= 8) {
      // the type is the block's first word: read the whole block only for the one wanted
      if (u32be(head, 4) === FRONT_COVER) return flacPicture(await read(file, at + 4, at + 4 + length));
      first ??= { at: at + 4, length };
    }
    if (head[0] & 0x80) break;
    at += 4 + length;
  }
  return first ? flacPicture(await read(file, first.at, first.at + first.length)) : null;
}

async function m4aPicture(file: File): Promise<FilePicture | null> {
  const moov = await readMoov(file);
  if (!moov) return null;
  let found: FilePicture | null = null;
  eachIlst(moov, (start, end) => {
    boxes(moov, start, end, (item, itemStart, itemEnd) => {
      if (item !== 'covr' || found) return;
      boxes(moov, itemStart, itemEnd, (type, dataStart, dataEnd) => {
        // data box: 4 bytes of type (13 JPEG, 14 PNG), 4 bytes of locale, then the image
        if (type === 'data' && !found && dataStart + 8 < dataEnd) found = picture(moov.subarray(dataStart + 8, dataEnd));
      });
    });
    return found !== null;
  });
  return found;
}

/** The file's own front cover (else its first picture), or null. Reads only the metadata
 * regions, never the audio, and never throws: a broken tag simply has no picture. The bytes stay
 * on this device; nothing here sends them anywhere. */
export async function readFilePicture(file: File): Promise<FilePicture | null> {
  try {
    const head = await read(file, 0, 12);
    if (head.length < 12) return null;
    if (ascii(head, 0, 3) === 'ID3') return await id3v2Picture(file);
    if (ascii(head, 0, 4) === 'fLaC') return await flacPictureOf(file);
    if (ascii(head, 4, 4) === 'ftyp') return await m4aPicture(file);
    return null;
  } catch {
    return null;
  }
}

// ---------- entry ----------

/** Read title, artist, album, genre and release year from the file's own tags, or null where none
 * are readable.
 * The read touches only the metadata regions, never the audio. */
export async function readFileTags(file: File): Promise<FileTags | null> {
  try {
    const head = await read(file, 0, 12);
    if (head.length < 12) return null;
    if (ascii(head, 0, 3) === 'ID3') return (await readId3v2(file, await read(file, 0, 10))) ?? readId3v1(file);
    if (ascii(head, 0, 4) === 'fLaC') return readFlac(file);
    if (ascii(head, 4, 4) === 'ftyp') return readM4a(file);
    // An mp3 without an ID3v2 header may still carry a v1 tag at the tail.
    return readId3v1(file);
  } catch {
    return null;
  }
}
