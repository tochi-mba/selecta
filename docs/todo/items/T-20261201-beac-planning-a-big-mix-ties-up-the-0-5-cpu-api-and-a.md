---
id: T-20261201-beac
title: Planning a big mix ties up the 0.5 CPU API, and a plan the browser gave up on keeps running
area: infra
status: open
priority: high
who: owner
created: 2026-12-01
source: staging outage 2026-12-01 (commit 7ca623a8)
commit:
---

A 48-song plan over a 120-song shortlist takes 9 s on one fast desktop core; the Render starter API has 0.5 CPU, so it runs 20 to 40 s or more there. The browser gives up at 45 s (ORDER_WITHIN_MS) and says 'could not plan this mix right now', but POST /api/planning/order is a sync route, so the server thread keeps planning, and each 'try again' starts another plan beside it. Every other request slows while a plan runs. 7ca623a8 stops this from failing Render's health check (the API was pulled); the cost to the person waiting remains. Done on PR #222 (cloud.one_plan_at_a_time): each account plans one mix at a time, a new plan stops the one already running, and a plan stops 45 s after it started, when its browser has given up. Still open: planning fits inside the 45 s on staging, and the API instance is sized for it (Standard is 1 CPU / 2 GB; a paid change, the owner's call) or the planning runs on the workers. Many accounts planning at once still share the one half CPU.

2026-12-06: Triage 2026-12-06: code in the planning route and the browser's wait; nothing here needs the owner.

2026-12-06: 2026-12-06: repo half done in f4a58057: besides one plan per account and the 45 s stop (PR #222), the API process now runs one plan at a time across accounts (plan_runs.PLANS_AT_ONCE); a waiting plan still stops when replaced or out of time. tests/test_plan_runs.py 7 passed. Left, the owner's paid call: whether the staging and production API services move from Render Starter (0.5 CPU) to Standard (1 CPU, 2 GB) in the Render dashboard (Settings, Instance type) for each API service. Before deciding, time one 48-song plan over a 120-song shortlist on staging (the browser's Make a mix; Render's log shows the POST /api/planning/order duration): under 45 s on Starter means no change is needed.
