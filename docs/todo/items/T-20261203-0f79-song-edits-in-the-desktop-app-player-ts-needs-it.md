---
id: T-20261203-0f79
title: Song edits in the Desktop app (player.ts needs its clock extracted first; it is at 990 lines)
area: local-app
status: open
priority: later
who: claude
created: 2026-12-03
source: docs/research/engine-audit-2026-12.md (DJ craft programme, 2026-12-03); DJ craft plan lane L2 (owner: song edits for the cloud modes only)
commit:
---

The DJ craft PR adds song edits (planner.song_edits: cut a cold intro, drop a weak verse, loop a groove, leave on the chorus) to the on-device and cloud-library modes only. The Desktop player (web/src/player.ts) and mix._join_to_file play song bodies untouched. web/src/player.ts is at 990 lines, so its source-time clock must be extracted into its own module first (as engine/layerClock.ts was for the scheduler). Good: the Desktop player plays an edit map and mix._join_to_file joins the same spans, with the same plan_edits cues, so export matches playback.
