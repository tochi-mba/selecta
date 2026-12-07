---
id: T-20261130-e0ff
title: Hosted cloud dock: the next song may not start while an iPhone is locked if it was not buffered
area: devices
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/background-play audit
commit: 18062085
---

web/src/cloud/useCloudPlayer.ts and web/src/devices/audioSpeaker.ts play one media element and start the next song from its 'ended' event. When the next song's file is not buffered yet, the start waits on network polling (PROXY_POLL_MS timers) with nothing playing, and Safari suspends a page with no sound within seconds, so the run can stop between songs with the screen locked. Buffer the next song earlier (from the start of the current one) or keep the element playing silence until the next song is ready, behind devices.background_play.

2026-12-06: Overtaken: 18062085 retired useCloudPlayer.ts, the one-element hosted player. The Cloud mix now plays through the browser engine (deviceMusicPlayer.ts), whose devices.background_play silent track plays while the mix plays or loads, so a locked iPhone keeps a sound session between songs. audioSpeaker.ts remains only for a venue zone's staff speaker, and it already copies the next two songs as each one starts.
