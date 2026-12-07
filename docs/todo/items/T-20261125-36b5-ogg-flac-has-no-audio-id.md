---
id: T-20261125-36b5
title: Ogg FLAC has no audio id
area: library
status: done
priority: later
who: claude
created: 2026-11-25
source: Audio identity build, 2026-11-25 (docs/engineering/audio-identity.md)
commit: 9638bf9e
---

FLAC in Ogg spreads its tags over several header packets (VORBIS_COMMENT, PICTURE), so skipping packet 1 as for Vorbis and Opus is not enough; the a1 rules give it no id and the whole-file hash identifies it. Good: a2 rules that use the mapping header's header-packet count and skip every metadata packet but STREAMINFO, in both implementations, with fixtures.

2026-12-06: audio_identity.py and audioIdentity.ts _ogg: FLAC mapping header (version 1, h>0, STREAMINFO), metadata packets checked and skipped, frames hashed. Kept prefix a1 (no existing id changes; documented in docs/engineering/audio-identity.md). tools/audio_identity_fixtures.py adds 3 same-id and 6 refusal fixtures; tests/test_audio_identity.py and web/src/media/audioIdentity.test.ts pass.
