---
id: T-20261125-c52a
title: Onboarding Connect: covers pour in as files are checked
area: library
status: done
priority: later
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 31930a9f
---

Plan 3.1: during the Connect step the real song count rolls (built) and covers should pour in as files are checked. The import does not hand the spine any file art yet (media/tags.ts reads it; ImportSnapshot carries only names and counts). Good: the snapshot carries the last few checked songs' embedded art blobs, and the step shows them arriving, real covers only (ADR-0478), nothing generated in their place.

2026-12-06: 9cd5d159 only deferred covers to a quiet import. Now media/art.ts watchArrivingCovers + rate-limited preview (PREVIEW_GAP_MS 1200, only while watched), onboarding/ArrivingCovers.tsx in VerifyStep, flag cloud.connect_covers (cloud_shell.json, requires library.art_embedded). web/src/media/arrivingCovers.test.ts, onboarding tests, css-ownership, motion-tokens, selector collisions pass.
