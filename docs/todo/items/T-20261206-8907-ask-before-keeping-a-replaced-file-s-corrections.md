---
id: T-20261206-8907
title: Ask before keeping a replaced file's corrections
area: library
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane library, 2026-12-06
commit:
---

T-20261125-7491 now re-analyses a Desktop file whose audio changed in place (the hash job deletes its analysis row when the new audio id differs from songs.audio_id_was). Its tempo and key corrections in song_overrides are kept as they were, so the Library shows an old correction over the new audio until the member clears it. Good: when a song's analysis is dropped for new audio, the Library marks its corrections as made for the earlier audio and asks the member to keep or clear them; until they answer, the measured values show. Needs a flag, a mark on song_overrides (or a separate table) set in the hash job's write, and the question in the song panel.
