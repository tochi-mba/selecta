---
id: T-20261129-8ee0
title: The draft privacy notice is behind what SelectaDJ now holds and does
area: legal
status: done
priority: high
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: b49c1a61
---

web/src/cloud/privacyNoticeDraftText.ts (shown behind cloud.privacy_notice_draft, off by default) was written when all music was uploaded. Now stale or missing: (1) 'Your music: the files you upload' leaves out music on a device, for which the account holds song details, the measurements the device sends (tempo, beats, key, sections, loudness; cloud.brain and cloud.device_analysis) and content fingerprints (ADR-0469), never audio or paths. (2) Rooms guests lists requests and votes only; reactions, rounds, dedications and the recap totals (ADR-0488) are also kept. (3) Covers and song details looked up on MusicBrainz and the Cover Art Archive (library.art_lookup, ADR-0478) are not named beside LRCLIB. (4) Two retention rows are stated that no code enforces (see the retention item filed the same day). Good: each sentence checked against the code before the owner and an adviser read it; no registered address or company number invented.

2026-11-29, added: (5) the Lucy line says she is sent the messages and the song titles and artists she needs. Each message also carries the names of the person's devices, which are open, how many songs each holds, which one is playing, the names and songs of their mixes, and the songs waiting in an open room (src/selecta/lucy/cloud_world.py). The server's own list of what is sent was corrected the same day (src/selecta/lucy/cloud_routes.py); the notice should match it.

**2026-11-29:** the notice must also list device names (as the person named them), which devices are open and what is playing among what Lucy's AI provider is sent: decided in T-20261129-8d8e.

2026-11-29: Device music, what Lucy's AI provider is sent (device names included, T-20261129-8d8e), room reactions, rounds and dedications, the free room record, MusicBrainz and the Cover Art Archive are in the draft. The two retention periods no job enforces are now marked as points to confirm and stay with T-20261129-ef04. Each point in square brackets is shown as a marked To confirm note.
