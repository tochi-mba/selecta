---
id: T-20261201-beac
title: Planning a big mix ties up the 0.5 CPU API, and a plan the browser gave up on keeps running
area: infra
status: open
priority: high
who: either
created: 2026-12-01
source: staging outage 2026-12-01 (commit 7ca623a8)
commit:
---

A 48-song plan over a 120-song shortlist takes 9 s on one fast desktop core; the Render starter API has 0.5 CPU, so it runs 20 to 40 s or more there. The browser gives up at 45 s (ORDER_WITHIN_MS) and says 'could not plan this mix right now', but POST /api/planning/order is a sync route, so the server thread keeps planning, and each 'try again' starts another plan beside it. Every other request slows while a plan runs. 7ca623a8 stops this from failing Render's health check (the API was pulled); the cost to the person waiting remains. Good: a plan stops when its browser goes away (or at most one runs per workspace), planning fits inside the budget on staging, and the API instance is sized for it (Standard is 1 CPU / 2 GB; a paid change, the owner's call) or the planning runs on the workers.
