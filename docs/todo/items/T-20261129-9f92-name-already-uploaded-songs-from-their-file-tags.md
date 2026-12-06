---
id: T-20261129-9f92
title: Name already uploaded songs from their file tags
area: storage
status: doing
priority: high
who: claude
created: 2026-11-29
source: owner, staging 2026-11-29
commit:
---

Uploads made before the tag fix are named from their file names (title '013 Victony FRE$H', artist 'Unknown artist'), and their album and genre are empty. New uploads read the file's own tags, and uploading a file again renames it. Good looks like: one pass over stored songs whose artist is still unknown that reads each file's tags from storage (in the upload sandbox, as audio_check._song_tags does) and names the song, without the member uploading anything again. Also check the genre reaches the song's row in the engine store, since the mix ideas choose songs by genre family.
