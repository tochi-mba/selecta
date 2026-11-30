---
id: T-20261130-16be
title: Walk the Service health page on staging against Render's own numbers
area: admin
status: open
priority: high
who: claude
created: 2026-11-30
source: feat/observe (Service health page)
commit:
---

After the next staging deploy, open Service health in the console and check against Render's metrics: memory now and peak match Render's memory graph (the page reads the cgroup working set, untested on Render's containers), the instance name is Render's (RENDER_INSTANCE_ID), a deploy shows as a clean stop and an out-of-memory restart as an end without a clean stop, requests per route group and percentiles are filled, and a browser that loses the API for a few seconds (block the API host in devtools) adds an episode under What members' browsers saw, including one sent as the page closes (keepalive, needs the sign-in token to resolve before unload). Record what was seen in the todo.
