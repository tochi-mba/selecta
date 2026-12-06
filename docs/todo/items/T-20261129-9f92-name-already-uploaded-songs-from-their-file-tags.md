---
id: T-20261129-9f92
title: Name already uploaded songs from their file tags
area: storage
status: done
priority: high
who: claude
created: 2026-11-29
source: owner, staging 2026-11-29
commit: 0274894c
---

Uploads made before the tag fix are named from their file names (title '013 Victony FRE$H', artist 'Unknown artist'), and their album and genre are empty. New uploads read the file's own tags, and uploading a file again renames it. Good looks like: one pass over stored songs whose artist is still unknown that reads each file's tags from storage (in the upload sandbox, as audio_check._song_tags does) and names the song, without the member uploading anything again. Also check the genre reaches the song's row in the engine store, since the mix ideas choose songs by genre family.

2026-12-06: Older uploads are named from their stored files' tags (storage.name_from_tags, default on): the maintenance leader queues one song.tags job a file (every 10 minutes, at most 200 a run, idempotency key per file hash so each file is read once), a cpu-light worker reads the file's tags in the upload sandbox without decoding it (sandbox.tags_in_sandbox, audio_check.read_tags), and the gateway's applier names the song only while its artist is still unknown. The genre lands on local_songs, which is the engine store's row for a Cloud song, so the mix ideas' genre families read it. tests/test_name_from_tags.py 10 passed (with the sandbox child importing this checkout), plus the pinned cpu-light handler sets and maintenance task names.
