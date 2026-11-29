---
id: T-20261129-8ee0
title: The draft privacy notice is behind what SelectaDJ now holds and does
area: legal
status: open
priority: high
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit:
---

web/src/cloud/privacyNoticeDraftText.ts (shown behind cloud.privacy_notice_draft, off by default) was written when all music was uploaded. Now stale or missing: (1) 'Your music: the files you upload' leaves out music on a device, for which the account holds song details, the measurements the device sends (tempo, beats, key, sections, loudness; cloud.brain and cloud.device_analysis) and content fingerprints (ADR-0469), never audio or paths. (2) Rooms guests lists requests and votes only; reactions, rounds, dedications and the recap totals (ADR-0488) are also kept. (3) Covers and song details looked up on MusicBrainz and the Cover Art Archive (library.art_lookup, ADR-0478) are not named beside LRCLIB. (4) Two retention rows are stated that no code enforces (see the retention item filed the same day). Good: each sentence checked against the code before the owner and an adviser read it; no registered address or company number invented.
