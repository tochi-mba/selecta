---
id: T-20261125-c287
title: No browser test sends a real Lucy message in Cloud
area: ci
status: done
priority: normal
who: claude
created: 2026-11-25
source: Found while fixing T-20261125-89f0; tests/e2e_cloud_server.py
commit: 531f6780
---

The cloud browser suite fills the turns meter through /test/usage and never runs a Lucy turn, because the test server has no scripted model. The routes are covered in Python (tests/test_lucy_cloud_limits.py), but nothing checks in a browser that the meter moves on the page after a message, or that the limit words render. Good: a scripted provider on the test server (app.state.lucy_cloud_provider) and one spec that sends a message and reads the meter.

2026-12-06: Found settled in the 6 Dec to-do check: web/e2e-cloud/lucy-usage.cloud.ts sends a real message to the scripted Lucy (tests/e2e_cloud_lucy.py) and checks the reply and the meter.
