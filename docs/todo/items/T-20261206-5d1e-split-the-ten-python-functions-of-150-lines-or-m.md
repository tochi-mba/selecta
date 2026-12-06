---
id: T-20261206-5d1e
title: Split the ten Python functions of 150 lines or more
area: infra
status: doing
priority: normal
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

planner_core/choose.py _score (227) and enumerate_candidates (157), workers/engine_handlers.py analyse (168), styles/wordplay.py _ride and phrase_roll, lucy/transition_context.py predict_transition, lucy/cloud_ops.py _build, recipes/mashup.py script_for, routes/song_requests.py consider_requests, routes/library.py library_page. Good: each split into named steps where tests pin the behaviour (planner and render goldens unchanged), or left whole with a note where splitting would hide the logic. The full list is in docs/engineering/code-smell-audit-2026-12.md.
