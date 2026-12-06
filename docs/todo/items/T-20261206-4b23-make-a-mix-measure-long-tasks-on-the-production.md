---
id: T-20261206-4b23
title: Make a Mix: measure long tasks on the production build with Chrome's CPU slowdown
area: shell
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane ui, 2026-12-06
commit:
---

The browser half of T-20261125-30f2, which needs a CPU slowdown the lane's tools cannot set (DevTools Performance panel, or CDP Emulation.setCPUThrottlingRate 4 from Playwright).

Steps: from web/, pnpm build:cloud-e2e; run tests/e2e_cloud_server.py on a free port; POST /test/seed {"user":"perf","songs":30,"seconds":6,"plan":"premium","catalogue":true}; set localStorage selecta-e2e-user to perf; open /mixes with nothing playing; slow the CPU 4x; for 60 s record long-animation-frame entries (they name the script, the function and the invoker, such as TimerHandler:setInterval or a fetch answer) and longtask entries.

Baseline without a slowdown, same build and steps (lane ui, 6 Dec, two 60 s runs, an empty library and 30 songs): no longtask and no long-animation-frame entry at all; a 1 ms timer chain saw at most 28 ms between turns against the hidden pane's 16 ms timer floor, so no task over about 12 to 28 ms. Reads in a minute: /api/playback/session 31 (REMOTE_POLL_MS 2 s; an unchanged answer keeps the view, so nothing is redrawn), /api/requests 2 (cloud.quiet_polls, T-20261130-8c24), and one each of /api/rooms/current, /api/local-media/holdings, /api/room-requests and /api/account/survey. If a 4x run still shows no task over 200 ms, close T-20261125-30f2 with these numbers: the 0.55 to 0.72 s tasks were measured on the dev build.
