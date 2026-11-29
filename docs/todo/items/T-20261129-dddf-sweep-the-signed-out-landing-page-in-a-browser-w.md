---
id: T-20261129-dddf
title: Sweep the signed-out landing page in a browser with each landing flag off
area: branding
status: open
priority: normal
who: claude
created: 2026-11-29
source: PR #172, landing page build (web/src/cloud/Welcome.tsx)
commit:
---

The Cloud flag sweep (web/e2e-cloud/flags.cloud.ts) signs a test person in and switches features off with a per-user rule, so it never opens the landing page a signed-out visitor sees. The five landing flags (cloud.welcome_jobs, cloud.try_blend, cloud.welcome_prices, cloud.welcome_durability, cloud.welcome_promises) are decided by the build alone and said on GET /api/status (src/selecta/flags/signed_out.py). Today they are held to the reflow contract by web/src/cloud/Welcome.test.tsx in jsdom, and listed under ELSEWHERE in the sweep. Good looks like: a signed-out pass in the sweep that starts the test service with each of the five off in SELECTA_FLAGS (or fulfils /api/status with it off), opens / at 320, 375 and 1280 px in light and dark, and checks nothing sticks out, no empty container or heading is left, and the part is gone. Then the five ELSEWHERE entries go.
