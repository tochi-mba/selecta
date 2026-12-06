---
id: T-20261206-5d1e
title: Split the ten Python functions of 150 lines or more
area: infra
status: done
priority: normal
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: 1820f2fd
---

planner_core/choose.py _score (227) and enumerate_candidates (157), workers/engine_handlers.py analyse (168), styles/wordplay.py _ride and phrase_roll, lucy/transition_context.py predict_transition, lucy/cloud_ops.py _build, recipes/mashup.py script_for, routes/song_requests.py consider_requests, routes/library.py library_page. Good: each split into named steps where tests pin the behaviour (planner and render goldens unchanged), or left whole with a note where splitting would hide the logic. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: All ten split into named steps, none over 150 lines: choose._score and enumerate_candidates, wordplay._ride and phrase_roll, mashup.script_for, transition_context.predict_transition, cloud_ops._build, song_requests.consider_requests, library.library_page and engine_handlers.analyse. Before-and-after runs (5,033 candidates, 40 wordplay and 219 mashup scripts, 3,540 predictions, the whole Lucy bundle) were byte-identical; planner, render golden, Lucy and route tests pass. Three more long functions filed as T-20261206-a191.
