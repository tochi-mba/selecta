---
id: T-20261207-4a02
title: Split the most complex planner and Lucy functions and the largest route installers
area: infra
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

planner_core/choose.py enumerate_candidates (complexity 67) and _score (55), planner_core/beam.py plan_set (60), lucy/transition_context.py _pick_predicted_moves (56), hosted_timeline.py timeline (48), routes/song_requests.py consider_requests (44), lucy/intent.py parse (43); route installers holding up to 57 handlers (admin/routes_console.py, routes/lucy.py, playback/api.py 834 lines, routes/library.py 824 lines); 11 Python files between 900 and 995 lines. Good: split by job with planner output byte-identical, route paths and order unchanged, files under 900 lines.
