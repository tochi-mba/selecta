---
id: T-20261206-0042
title: POST /api/hosted/mixes/plan has no web caller since the hosted shell was retired
area: infra
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane smells-web, 2026-12-06
commit:
---

src/selecta/routes/hosted_render.py serves POST /api/hosted/mixes/plan (with its rate limit in ratelimit.py and tests in test_hosted_edges.py and the tenant isolation tests), but since Wave A (c1c56d7b) nothing in web/src calls it; the hosted card's words for it (poolWords, renderDetail, analysedWords in hostedWords.ts) were deleted as dead code on 6 Dec. Good: either a surface plans hosted mixes through it again, or the route, its rate limit rule and its tests go.
