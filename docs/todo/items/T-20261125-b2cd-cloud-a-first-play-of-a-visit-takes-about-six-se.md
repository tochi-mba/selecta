---
id: T-20261125-b2cd
title: Cloud: a first Play of a visit takes about six seconds to start sound
area: devices
status: done
priority: normal
who: claude
created: 2026-11-25
source: Cloud e2e drift fix (aa83), local-first-mixes spec, 2026-11-25
commit: d5522497
---

Seen locally (one worker, SQLite) for a grandfathered account mixing a device song with a hosted one: after Play on Make a Mix the shell says Your new mix is playing at once, but the player stays at 0:00 for about six seconds before playHere claims the audio lock and sound starts, and the hosted next song is resolved only after that. Find what the first press waits for (device registration, holdings, the hosted prepare call or the stretch module load) and start sooner, or say what it is waiting for.

2026-12-06: Traced the first press: starter (AudioContext plus the worklet probe, 32 blocks of 128 frames, about 93 ms at 44.1 kHz, bounded by PROBE_WAIT_MS 2 s), a session refresh round trip, a render for the new speaker, the take-over round trip, then speaker.start, whose first resolve called CloudSeams.songAt. songAt waited for the seams to be followed, which only happened in an effect after the speaker rendered: measured in cloudSeams.test.ts with fake timers, a resolve before the follow takes exactly LOSSLESS_WAIT_MS (2500 ms) and 0 ms after it. The press now follows the pairs already worked out for the mix, so that wait is gone; the rest is two server round trips plus decode. The hosted next song still resolves after the first starts, by design (it is prepared ahead). cloudSeams.test.ts and deviceMusicPlayer tests pass; a real-browser timing is for the lead's browser pass.
