---
id: T-20261206-5a3e
title: P0136 lab INP is over 200 ms on Listen and Discover: key presses wait on paint
area: local-app
status: open
priority: now
who: claude
created: 2026-12-06
source: to-do clear, lane ci, 2026-12-06
commit:
---

web/e2e/p0136-responsiveness.e2e.ts fails on PR #238's shard 3 (run 47645005769: /listen 208, /mix/current/edit 208, /mixes/mine 224, /workshop 208 ms) and locally (dist-e2e-ci, 1440x900: /listen 312 ms, /discover 240 ms; budget 200). It passed on 173afc5c with no web change since, so it sits on the edge. Event Timing on Listen: Escape closing the command palette is a 160 ms keydown with only 50 ms of script, and each Tab keyup is 80 ms with 0 ms of script, so the time is style, layout and paint after the press, not handlers. On Discover a Tab keyup to 'See analysis progress' is 176 ms with no script. Good: profile a Tab press on Listen in Edge's performance panel, find the paint (ambient layer, backdrop filters, the visualizer canvas, focus ring transitions), make it cheaper, and the spec passes unchanged.
