# Audio identity

A song is identified by its audio, not by its whole file (owner decision, 2026-11-25, to-do item
T-20261125-bcae). Editing a title, adding artwork or letting another player write a rating
changes the file's bytes but not its audio, so it must not turn the song into a new one that
loses its measurements, corrections and seam history. Flag: `library.audio_identity` (both
modes). Off, no audio id is computed, sent, stored or matched.

Two implementations follow this page byte for byte: `src/selecta/library/audio_identity.py` and
`web/src/media/audioIdentity.ts`. Both are checked against the same fixtures,
`tests/fixtures/audio_identity/manifest.json`, written by `tools/audio_identity_fixtures.py`.

## The audio id

`a1:` followed by the SHA-256, in 64 lower-case hex digits, of the **encoded audio payload
bytes** of the file, as the ranges below pick them out, in file order, concatenated with nothing
between them. `a1` is the version of these rules; any change to them is a new prefix.

- It hashes encoded bytes, never decoded samples: decoders differ between Python and browsers,
  so decoded audio would not give a stable id. The same recording as MP3 and as FLAC therefore
  stays two songs. That is intended.
- A file whose format is not recognised, or which breaks any rule below, has **no audio id**
  (null). Identity then falls back to the whole-file hash exactly as before. Never guess.
- If the picked ranges hold zero bytes in total, the file has no audio id.
- It is computed by streaming. An implementation may read small headers out of order and keep a
  list of ranges, but never holds the file, or the payload, in memory a second time.

The format is found from the bytes, never from the file name, in this order:

1. `RIFF` at 0 and `WAVE` at 8: WAV. `RF64` at 0 and `WAVE` at 8: RF64.
2. `FORM` at 0 and `AIFF` or `AIFC` at 8: AIFF.
3. `ftyp` at 4: MP4.
4. `OggS` at 0: Ogg.
5. Otherwise skip every ID3v2 tag at the start (below). Then `fLaC` there: FLAC. A valid MPEG
   frame header there, or anywhere after at least one ID3v2 tag: MP3. Anything else: no id.

All sizes are unsigned. "Past the end" means beyond the file's size, and is always no id.

## ID3v2 at the start

At offset `p`: `ID3`, then major version `v` (2, 3 or 4), a revision byte that is not 0xFF, a
flags byte, and four size bytes each below 0x80 (otherwise it is not a tag, and the walk stops).
The tag is `10 + size` bytes, where size is the 28-bit syncsafe value
`(b0 << 21) | (b1 << 14) | (b2 << 7) | b3`, plus 10 more when `v == 4` and flag bit 0x10 (footer)
is set. Past the end: no id. Repeat at the next offset: there can be several tags.

## MP3 and raw MPEG audio

**Start.** After the ID3v2 tags, skip bytes up to the first valid frame header. Taggers change
padding and sometimes leave stray bytes; the audio starts at the frame. A valid frame header is 4
bytes `b0..b3` with: `b0 == 0xFF`, `(b1 & 0xE0) == 0xE0`, version bits `(b1 >> 3) & 3 != 1`,
layer bits `(b1 >> 1) & 3 != 0`, bitrate index `b2 >> 4 != 15`, sample rate index
`(b2 >> 2) & 3 != 3`. With no ID3v2 tag the header must be at offset 0. No header before the end
(as computed below): no id.

**End.** Let `start` be where the leading ID3v2 tags end (0 when there are none). Start with
`end` = the file size, then strip trailing tags; each check below applies only when its whole
block lies at or after `start`, and a block that would reach before `start` is no id:

1. ID3v1, once: when the 128 bytes before `end` start with `TAG`, `end -= 128`; and only then,
   when the 227 bytes before `end` start with `TAG+`, `end -= 227`.
2. Then repeat until none applies:
   - APEv2: the 32-byte footer before `end` starts with `APETAGEX`. Version (LE u32 at 8) must
     be 1000 or 2000 and tag size `s` (LE u32 at 12, counting the items and the footer) at
     least 32, or no id. Flags (LE u32 at 20) bit 31 says a 32-byte header precedes the items.
     `end -= s + (32 if bit 31 else 0)`.
   - Lyrics3v2: the 9 bytes before `end` are `LYRICS200`, the 6 before those are ASCII digits
     giving `n`; the block is `n + 15` bytes and starts with `LYRICSBEGIN`. `end -= n + 15`.
     Digits that are not digits, or a block not starting `LYRICSBEGIN`: no id.
   - An appended ID3v2.4 tag: the 10 bytes before `end` are `3DI`, a version byte of 4, a
     revision, a flags byte and a syncsafe size `s` (each byte below 0x80). `end -= s + 20`.
   - Lyrics3v1: the 9 bytes before `end` are `LYRICSEND`: no id (it has no size to trust).

**Hash** `[first frame, end)`. The Xing, Info or VBRI frame, if present, is the first frame and
is kept: it is part of the audio stream and taggers do not rewrite it.

## FLAC

After any ID3v2 tags, `fLaC`, then metadata blocks: one header byte (bit 7: last block, bits 0
to 6: type) and a 24-bit big-endian length, then that many bytes. The first block must be
STREAMINFO (type 0, length 34); type 127 is invalid. Walk until a block with the last flag. The
next two bytes must be a frame sync: `0xFF` then `0xF8` or `0xF9`. **Hash** from that frame (at
`f`) to the end, minus a trailing ID3v1 tag: the last 128 bytes, when `size - 128 >= f` and they
start `TAG`. Anything past the end,
or a missing sync: no id. Tag edits rewrite VORBIS_COMMENT, PICTURE and PADDING blocks, which this
skips.

## MP4, M4A, M4B (ISO BMFF)

Walk top-level boxes from offset 0. A box is a big-endian u32 `size` and a 4-byte type. Size 1:
a big-endian u64 follows and the header is 16 bytes. Size 0: the box runs to the end of the file.
Otherwise the header is 8 bytes. A size smaller than its header, or a box past the end: no id.
The first box must be `ftyp`. **Hash** the payload (after the header) of every `mdat` box, in file
order. No `mdat`: no id. Tag edits rewrite `moov`, `udta` and `free` and may move `mdat` (its
chunk offsets live in `moov`), which this ignores.

## WAV and RF64

`RIFF` (LE u32 size `r`) `WAVE`. The chunk area ends at `8 + r`; if that is past the end: no id.
Chunks start at 12: a 4-byte id and an LE u32 size, then the data, then one pad byte when the
size is odd. Walk while 8 bytes of header fit before the area's end; a chunk whose data runs past
the area's end: no id (its pad byte may be missing). Exactly one `data` chunk must be found, or no
id. **Hash** the `data` chunk's data. Anything after the RIFF area (a stray ID3 tag) is ignored.

RF64: the same, except the RIFF size is `0xFFFFFFFF` and the first chunk must be `ds64` (at
least 28 bytes): its LE u64 at 0 is the real RIFF size, its LE u64 at 8 the real `data` size. A
`data` chunk whose size field is `0xFFFFFFFF` takes the `ds64` size. Any other chunk with size
`0xFFFFFFFF`: no id.

## AIFF and AIFC

`FORM` (BE u32 size `r`) and `AIFF` or `AIFC`. Chunks as in WAV but big-endian and starting at
12, area ending at `8 + r`. Exactly one `SSND` chunk: its data opens with a BE u32 `offset` and a
BE u32 block size; the sound data is `size - 8 - offset` bytes from `data + 8 + offset`. A size
below 8, or an offset beyond it: no id. **Hash** the sound data.

## Ogg (Vorbis, Opus and FLAC)

Pages run back to back from offset 0 to the end of the file; anything else is no id. A page is
`OggS`, version 0, a header type byte (0x01 continued, 0x02 first, 0x04 last), an 8-byte granule
position, an LE u32 serial number, an LE u32 sequence number, a 4-byte checksum (not checked), a
segment count `n` and `n` lacing values. The body is the sum of the lacing values. A page past
the end: no id.

The first page must have the 0x02 flag; its serial number names the stream. Pages of other
serial numbers are skipped whole (their bytes are never hashed). A page of the stream after its
0x04 page: no id. Packets are rebuilt from the stream's segments: a lacing value below 255 ends a
packet. A page's 0x01 flag must be set exactly when a packet is unfinished from the page before,
or no id. An unfinished packet at the end: no id.

Packet 0 must start `\x01vorbis` (then packet 1 must start `\x03vorbis`), `OpusHead` (then
packet 1 must start `OpusTags`) or `\x7fFLAC` (FLAC in Ogg, below); anything else is no id. For
Vorbis and Opus, **hash** every packet except packet 1 (the comment header, which tag edits
rewrite), in order, as plain concatenated bytes. Page headers are never hashed, so re-paging after
a tag edit, new sequence numbers and new checksums do not change the id.

**FLAC in Ogg** (added 2026-12-06, T-20261125-36b5). Packet 0 is the mapping header: `\x7fFLAC`,
a major version byte that must be 1, a minor version byte, a BE u16 count `h` of the header
packets that follow, `fLaC`, then a STREAMINFO block header (type 0, length 34) and its 34 bytes;
a packet 0 shorter than 51 bytes is no id. `h` of 0 means "not known" and is no id: the rules
never guess where the tags end. Packets 1 to `h` are metadata blocks (VORBIS_COMMENT, PICTURE,
PADDING and so on): the low 7 bits of each one's first byte must not be 0 (a second STREAMINFO)
or 127. Packet `h + 1` must start with a frame sync, `0xFF` then `0xF8` or `0xF9`; no packet after
the headers, or no sync, is no id. **Hash** every packet after packet `h`, in order, as plain
concatenated bytes: the audio frames alone, as native FLAC hashes them. Packet 0 and every
metadata packet are skipped, so a tag or picture edit, which may add header packets and change
`h`, keeps the id.

The prefix stays `a1`: the FLAC in Ogg rules only give an id to files that had none before, so
no file's existing id changes.

## Not covered

WMA, AAC in ADTS without ID3, Musepack, WavPack, APE, DSD and every other format: no id, so the
whole-file hash identifies them, as before.

## Where the whole-file hash stays

- Uploads verify the stored bytes with the file's SHA-256 (`assets.sha256`). An uploaded copy is
  always the exact bytes it was hashed from.
- Sharing measurements across accounts by possession proof (`storage/shared_derivations.py`)
  keeps keying on the file hash. **Cross-account matching is never widened to the audio id**: an
  audio id is a claim from a device, not proof of holding the bytes.
- The catalogue row (`local_songs`) stays unique per (workspace, file hash).

## Desktop

`songs.audio_id` (migration `lib0004audioid`, nullable, indexed; "" once read and found to have
no id). With `core.engine_store` and `library.audio_identity` on, the hash job fills
`content_hash` and `audio_id` in one read, and analysis records both. A Desktop song is its row,
keyed by path, so a re-tagged file always kept its analysis and corrections and is never
re-analysed for it. What the audio id adds: `db.upsert_song` clears both hashes when size or time
changes, the job fills them again, and the features stored under
`songs.audio_features_key(workspace, audio_id, version)` are found under the same key. Reads try
that key, then `features_key` (file hash), then `features/{song_id}.npz`; nothing is deleted.

Neither the job nor analysis's hash reads a file the system marks as not on this computer
(Windows offline or recall attributes, macOS dataless); any read error skips the song for a later
pass.

A file moved or renamed inside a library folder stays the same song (`library.moved_files`,
`library/moved.py`). When a scan finds new files and misses others, it reads each new file that
could be one of the missing songs (the same kind of file, within 1.5 s of its length) for its audio
id and file hash. A new file whose audio id matches exactly one song the scan was about to forget
takes that song's row, in the write that saves the new file's record, so its analysis,
corrections and ratings follow it. Never when the old file is there again, when another row of
the library has the same audio id, when two new files have it, or for a song of another folder
or one held back as a drive that's away; then the new file is a new song, as before. A scan that
misses nothing reads nothing more.

A file whose audio changed in place (same path, other audio) is analysed again. When the scan sees
a file's size or time change it keeps the audio id the file had in `songs.audio_id_was`
(migration `lib0013audiowas`) as it clears `audio_id`. The hash job compares the id it reads with
that one: the same id (a tag edit) keeps everything; a different one deletes the song's analysis
row in the same write, so analysis runs again from the start. An empty id ("", a file it can't
place) says nothing about the audio, so nothing goes. Corrections in `song_overrides` stay as
they are. With `library.audio_identity` off the earlier id waits, and the job compares once the
flag is on; analysis that records a new id clears it.

## Cloud: the same song with new bytes

`local_songs.audio_id` (nullable; index on (workspace_id, audio_id), not unique) and the table
`local_song_hashes` (workspace, song, file hash; unique per (workspace, file hash)): the other
file hashes known for a song. A device sends `audio_id` beside `content_sha256` when it
registers a song; the server takes it only when it is `a1:` and 64 lower-case hex digits, and
refuses the request otherwise.

The rule, in one transaction, with registrations of one workspace taking turns (a PostgreSQL
transaction lock per workspace; SQLite writers already queue):

1. A file hash the workspace knows, as a row's own hash or in `local_song_hashes`, is that song,
   as before. A row with no audio id takes the one sent (this is how older rows fill in lazily).
2. A new file hash with an audio id that exactly one row of this workspace has, and that row is
   not deleted: the same song. Its row, id, facts, corrections and availability stay; the new
   file hash is added to `local_song_hashes`. The row's own hash never changes, so an uploaded
   copy (stored under the old hash) still matches it, and shared measurements keep using the
   hash the server verified.
3. No match, two or more rows, or a deleted match: a new song, exactly as before. A wrong merge
   loses a member's data; a missed merge only costs a re-measure.

With `storage.upload_identity` off, an upload (`storage/catalogue_link.py`) finds its song by the
row's own hash only; with it on, uploads follow the rules in "Uploads" below. The browser computes
the audio id in the same read as the file hash where the file is hashed
whole (up to 64 MB), and in a second streamed pass otherwise (`audioIdentity.fileIdentity`). It
keeps the id beside the file hash (derived kind `audio`, version `a1`, keyed by the file hash), so
a file already seen is not read again. A file the import memo recognises without reading is never
read for it: it sends a kept id or none. Older catalogue rows fill in when a device next really
hashes the file (a new browser, a changed file, a folder picked afresh) and registers it.

With the flag off the columns exist (migrations are not feature switches) but stay empty and are
never read or matched, and the server drops any `audio_id` it is sent.

## Uploads: the same song from a device

Flag: `storage.upload_identity` (needs `cloud.uploads`; code in `storage/upload_identity.py`). A
member uploading a song a device already registered must land on that same row, so its facts,
corrections, seams, mixes, drafts, requests and ratings stay with it.

- **An upload may name its song** (`song_id`, and the device's `audio_id`, on a file of
  `POST /api/uploads/plan`; kept in `upload_sessions.song_id`). The plan refuses the file
  (`refusal_code: song_mismatch`) unless the declared file hash is one of the song's hashes, or
  the declared audio id is the song's. A file hash already known for another song is never
  this one. Acceptance checks again with the hash the server computed and the audio id it reads
  from the staged bytes (`library/audio_identity.py`, after the sandbox accepted the file); a
  mismatch is rejected with `rejection_code: song_mismatch` and its storage released.
- **Without a named song**, the file hash (the row's own or one in `local_song_hashes`) finds the
  song; else the audio id the server read, when exactly one live row has it
  (`register_songs(..., audio_ids=True)`). Two or more rows with that audio id is unsure: the
  upload becomes a version (`duplicate_of`) of the first one's group, named as that song, never
  a song that looks separate. No match is a new song, named from the file, as before.
- **A reused row keeps** its own hash (the new one is recorded in `local_song_hashes`), title,
  artist and album; a row with no audio id takes the one the server read.
- **"Already in your cloud library"**: the upload duplicate check also answers for a song with a
  live upload under any of its hashes (venue uploads never count), and `POST /api/uploads/preview`
  says so per file before anything is sent.
- **Measurements.** An uploaded song whose only facts are a device's is measured by the worker,
  matched through any of its hashes (`hosted_facts.unmeasured`); the worker's facts replace the
  device's (`facts.wins`), a song with a worker's facts is never measured again, and the member's
  corrections (`song_overrides`) still win.

Off: none of this runs, the named song and audio id are dropped unread, and the preview route
answers 403 `flag_off`.
