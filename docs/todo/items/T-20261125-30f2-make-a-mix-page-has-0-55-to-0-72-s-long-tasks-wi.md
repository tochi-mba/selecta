---
id: T-20261125-30f2
title: Make a Mix page has 0.55 to 0.72 s long tasks with nothing playing on a slow CPU
area: shell
status: open
priority: normal
who: claude
created: 2026-11-25
source: hosted player rework, walkthrough section 8, 2026-11-25
commit:
---

With Chrome's CPU 4x slowdown and no playback, the Make a Mix page of a hosted account had a main-thread task of 0.55 to 0.72 s every few seconds (dev build, Playwright long-task observer). Profile the production build on a phone-class CPU and find what runs.

2026-12-06: lane ui. Re-measured on the production build (pnpm build:cloud-e2e served by tests/e2e_cloud_server.py), Make a Mix of a hosted account with nothing playing, empty and with 30 songs, 60 s each, without a CPU slowdown (the lane's browser tools cannot set one): no longtask or long-animation-frame entry at all, and no main-thread task over about 12 to 28 ms. The playback session read every 2 s keeps its view when nothing changed, so it redraws nothing; the Requests list is now read every 30 s while the event stream is live (T-20261130-8c24). The 0.55 to 0.72 s tasks were on the dev build. The slowed-down run is T-20261206-4b23, filed for the lead's browser pass.
