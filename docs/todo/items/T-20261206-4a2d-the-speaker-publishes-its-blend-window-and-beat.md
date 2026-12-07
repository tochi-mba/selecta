---
id: T-20261206-4a2d
title: The speaker publishes its blend window and beat phase for the room feed
area: rooms
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane rooms, 2026-12-06
commit:
---

The room feed now carries the playing song's catalogue cover (rooms.display_covers) and measured tempo (rooms.feed_tempo), but two things only the speaker knows are missing: the blend's start and switch point on the session clock (so the room screen's colour can travel from this song's hue to the next with mixHue from web/src/feel/hue.ts during a hand-over, ADR-0477), and the beat phase (server analysis keeps no first-beat time, so the bars follow the tempo anchored at the play's start, not the exact beat). Good looks like: the speaker's scheduler (web/src/engine/scheduler.ts, Devices area) reports its next blend window and the current beat phase with its playback position, the playback session stores them, and rooms/pulse.py passes them to the display (hand-over hue) and to rooms/beat.ts (phase).
