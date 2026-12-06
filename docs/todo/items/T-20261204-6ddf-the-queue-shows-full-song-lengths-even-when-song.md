---
id: T-20261204-6ddf
title: The queue shows full song lengths even when song edits shorten them
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: a69d1d55
---

ListenQueue cannot see future edits. Good: show edited lengths or say lengths may shorten.

2026-12-06: Took the item's second option: with planner.song_edits on, Listen's queue says its times are each song as recorded and that an edit can make a song play shorter or longer (a later song's edit is only asked as its own transition out is planned, so no edited length can be shown honestly). Test: web/src/cloud/ListenQueue.test.tsx.
