---
id: T-20261206-a803
title: An Ogg upload cut short on a page boundary is kept as a shorter song
area: storage
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

The upload sandbox (src/selecta/storage/audio_check.py) only catches a cut-short Ogg file when mutagen reads its length as 0 or libsndfile fails part way. A 3 s Ogg Opus cut in half reads as a whole 0.97 s stream and is kept (checked 2026-12-06 with audio_check.inspect); the HOSTILE entry 'Ogg cut in half' only passes because the 3 s Vorbis test file has a single audio page. Good looks like: an Ogg stream whose last page lacks the end-of-stream flag (header_type 0x04) is refused as truncated, once real files from common encoders (ffmpeg, opusenc, oggenc, libsndfile) are shown to set it; add 'Opus cut in half' to HOSTILE in tests/upload_hostile_files.py.
