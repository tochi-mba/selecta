import { describe, expect, it } from 'vitest';
import { genreOf, ID3_GENRES, readFileTags, yearOf } from './tags';

/** Genre and year from the file's own tags (lucy.cloud_tags): ID3v2 TCON in its numbered forms,
 * TDRC and TYER, ID3v1's genre byte, Vorbis GENRE and DATE, MP4 ©gen, gnre and ©day. */

const bytes = (...parts: (number[] | Uint8Array | string)[]): Uint8Array => {
  const chunks = parts.map((part) => (typeof part === 'string' ? new TextEncoder().encode(part) : part instanceof Uint8Array ? part : Uint8Array.from(part)));
  const out = new Uint8Array(chunks.reduce((sum, chunk) => sum + chunk.length, 0));
  let at = 0;
  for (const chunk of chunks) { out.set(chunk, at); at += chunk.length; }
  return out;
};
const latin1 = (text: string) => Uint8Array.from([...text].map((char) => char.charCodeAt(0)));
const be32 = (value: number) => [(value >>> 24) & 0xff, (value >>> 16) & 0xff, (value >>> 8) & 0xff, value & 0xff];
const le32 = (value: number) => [value & 0xff, (value >>> 8) & 0xff, (value >>> 16) & 0xff, (value >>> 24) & 0xff];
const syncsafe = (value: number) => [(value >> 21) & 0x7f, (value >> 14) & 0x7f, (value >> 7) & 0x7f, value & 0x7f];
const file = (data: Uint8Array, name = 'song.mp3') => new File([data as BlobPart], name);

function frame(major: 3 | 4, id: string, payload: Uint8Array): Uint8Array {
  return bytes(id, major === 4 ? syncsafe(payload.length) : be32(payload.length), [0, 0], payload);
}
function id3(major: 3 | 4, frames: Uint8Array[]): Uint8Array {
  const body = bytes(...frames, new Uint8Array(16));
  return bytes('ID3', [major, 0, 0], syncsafe(body.length), body, new Uint8Array(64));
}
const text = (major: 3 | 4, id: string, value: string) => frame(major, id, bytes([3], value));

describe('genre names', () => {
  it('reads ID3 numbered genres, refinements and several values', () => {
    expect(genreOf(['(127)'])).toBe('Drum & Bass');
    expect(genreOf(['17'])).toBe('Rock');
    expect(genreOf(['(17)Indie Rock'])).toBe('Indie Rock');
    expect(genreOf(['(35)(3)'])).toBe('House; Dance');
    expect(genreOf(['Dance', 'House', 'Dance'])).toBe('Dance; House');
    expect(genreOf(['((Not a number)'])).toBe('(Not a number)');
    expect(genreOf(['(RX)'])).toBe('Remix');
    expect(genreOf(['', '  '])).toBeUndefined();
    expect(ID3_GENRES[3]).toBe('Dance');
  });

  it('reads a year from a date and refuses one out of range', () => {
    expect(yearOf('2014')).toBe(2014);
    expect(yearOf('2014-05-01T07:00:00Z')).toBe(2014);
    expect(yearOf('1820')).toBeUndefined();
    expect(yearOf('soon')).toBeUndefined();
  });
});

describe('ID3', () => {
  it('reads a v2.4 genre with several values and the recording year', async () => {
    const data = id3(4, [
      text(4, 'TIT2', 'Beautiful Places'),
      text(4, 'TPE1', 'Tiesto'),
      frame(4, 'TCON', bytes([3], 'Dance\0Electronic')),
      text(4, 'TDOR', '2009'),
      text(4, 'TDRC', '2014-05-01'),
    ]);
    expect(await readFileTags(file(data))).toEqual({ title: 'Beautiful Places', artist: 'Tiesto', genre: 'Dance; Electronic', year: 2014 });
  });

  it('reads a v2.3 numbered genre and TYER', async () => {
    const data = id3(3, [text(3, 'TIT2', 'Roller'), frame(3, 'TCON', bytes([0], latin1('(127)'))), text(3, 'TYER', '2001')]);
    expect(await readFileTags(file(data))).toEqual({ title: 'Roller', genre: 'Drum & Bass', year: 2001 });
  });

  it('reads the ID3v1 genre byte and year at the end of the file', async () => {
    const tail = new Uint8Array(128);
    tail.set(latin1('TAG'), 0);
    tail.set(latin1('Song'), 3);
    tail.set(latin1('Band'), 33);
    tail.set(latin1('1999'), 93);
    tail[127] = 35;
    expect(await readFileTags(file(bytes(new Uint8Array(400), tail)))).toEqual({ title: 'Song', artist: 'Band', genre: 'House', year: 1999 });
  });
});

describe('FLAC and MP4', () => {
  it('reads Vorbis GENRE and DATE', async () => {
    const comments = ['TITLE=Inner City', 'GENRE=Drum & Bass', 'GENRE=Jungle', 'DATE=1995-03-01'].map((entry) => bytes(le32(new TextEncoder().encode(entry).length), entry));
    const block = bytes(le32(6), 'vendor', le32(comments.length), ...comments);
    const data = bytes('fLaC', [0, 0, 0, 34], new Uint8Array(34), [0x84, (block.length >> 16) & 0xff, (block.length >> 8) & 0xff, block.length & 0xff], block, new Uint8Array(32));
    expect(await readFileTags(file(data, 'song.flac'))).toEqual({ title: 'Inner City', genre: 'Drum & Bass; Jungle', year: 1995 });
  });

  const box = (type: string, ...children: Uint8Array[]) => {
    const body = bytes(...children);
    return bytes(be32(body.length + 8), latin1(type), body);
  };
  const m4a = (...items: Uint8Array[]) => bytes(
    box('ftyp', bytes('M4A ', be32(0))), box('mdat', new Uint8Array(40)),
    box('moov', box('udta', box('meta', bytes([0, 0, 0, 0]), box('ilst', ...items)))),
  );
  const item = (type: string, value: Uint8Array, kind = 1) => box(type, box('data', bytes(be32(kind), be32(0), value)));

  it('reads ©gen and ©day', async () => {
    const data = m4a(item('\xa9nam', bytes('Night')), item('\xa9gen', bytes('Deep House')), item('\xa9day', bytes('2018-01-01T00:00:00Z')));
    expect(await readFileTags(file(data, 'song.m4a'))).toEqual({ title: 'Night', genre: 'Deep House', year: 2018 });
  });

  it('reads the numbered gnre atom (the ID3 genre plus one)', async () => {
    const data = m4a(item('\xa9nam', bytes('Old')), item('gnre', Uint8Array.from([0, 4]), 0));
    expect(await readFileTags(file(data, 'song.m4a'))).toEqual({ title: 'Old', genre: 'Dance' });
  });

  it('a file whose only tag is its genre is still read', async () => {
    expect(await readFileTags(file(m4a(item('\xa9gen', bytes('Afrobeats'))), 'song.m4a'))).toEqual({ genre: 'Afrobeats' });
  });
});
