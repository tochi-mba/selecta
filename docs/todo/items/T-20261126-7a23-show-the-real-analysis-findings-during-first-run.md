---
id: T-20261126-7a23
title: Show the real analysis findings during first run, and open Why this transition for the first blends
area: shell
status: done
priority: high
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 554cb5b9
---

Showing the work raises how much people value a result (labor illusion, Buell and Norton 2011; operational transparency, Buell, Kim and Tsay 2017), most of all when quality is hard to judge, as with music analysis. Today first-run progress shows counts (ADR-0141) and the reason for each blend is folded away in a details element (web/src/views/Now.tsx, WhyThisTransition, flag listen.why_transition).

Good looks like: while the library is analysed, real findings arrive as they are measured ('124 BPM, key 8A', 'lyric link: midnight to Midnight City'). On the first few blends a member hears, Why this transition is open by default, then folds away. Never add a delay to look busy, never show retries as progress, and never slow anything during a live room. Needs a flag.

2026-11-29: built on PR #172. Flag `library.live_findings`: a short list of what was just measured (a song's tempo and key, a lyric link, a harmonic match, two songs whose keys and tempos fit), on Getting your songs ready and the Workspace's analysis panel from the server (`GET /api/songs?order=analysed`, `/links`, `/discoveries`), and with Connect music in Cloud from the device profiler (`web/src/cloud/findingsFeed.ts`). Lines appear when a measurement lands and at no other time; a screen reader hears one sentence per batch, at most every 20 seconds. Flag `listen.why_first_blends`: for a device's first three blends heard, Why this transition sits open under Up Next and leads with one plain sentence built from the measured tempos and keys (`web/src/views/WhyThisTransition.tsx`), then folds into DJ controls as before. Left for Cloud first run: T-20261129-50b5. Not checked in a browser by the builder; the coordinator runs the browser checks.
