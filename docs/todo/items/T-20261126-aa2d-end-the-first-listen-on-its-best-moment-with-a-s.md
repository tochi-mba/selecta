---
id: T-20261126-aa2d
title: End the first listen on its best moment with a short recap
area: shell
status: done
priority: normal
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 554cb5b9
---

People judge an experience mostly by its peak and its end (peak-end rule; Alaybek et al. 2022 meta-analysis, r=0.58). The first mix should start near its strongest seam, and the first listening session should end with a short recap: the best blend, lyric links found, how many songs flowed, not a paywall. web/src/rooms/RoomRecap.tsx already does this for rooms and is the pattern to reuse. Only true numbers. Needs a flag.

2026-11-29: built on PR #172. Flag `listen.first_recap`: when a first listen stops after a blend, or pauses after two, Listen shows how many songs flowed, the best blend (the member's own thumb first, else the planner's highest score among the blends heard) and any lyric links heard, with Keep listening, or Make another mix at the end. Every number comes from blends the player reported as heard to their end (`web/src/views/firstListen.ts`); nothing in it is for sale. Flag `mixes.first_peak` (the app on a computer): a member's first mix opens on the song, from the planner's own opening shortlist, whose hand-off the planner rates highest (`src/selecta/planner_core/first_listen.py`), and the build answer carries each hand-off's score. Left: the same for a Cloud mix, and bringing the first blend to within about a minute (T-20261129-0765). Not checked in a browser by the builder.
