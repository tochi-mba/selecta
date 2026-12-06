---
id: T-20261204-b2ee
title: The hosted analysis refresh runs whether or not tone match is on
area: infra
status: dropped
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

It spends spare-time budget for tone bars nobody uses yet. Good: decide whether to gate it on render.tone_match.

2026-12-06: Stale, found in the 6 Dec to-do check: render.tone_match is on by default since eb492aee (src/selecta/flags/moves.json), so the refreshed tone bars are always used.
