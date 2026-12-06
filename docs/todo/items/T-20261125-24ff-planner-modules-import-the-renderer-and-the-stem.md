---
id: T-20261125-24ff
title: Planner modules import the renderer and the stem separator
area: local-app
status: done
priority: high
who: claude
created: 2026-11-25
source: ADR-0479 and the owner's plan approval, 2026-11-25
commit: be4aa76b
---

planner/choose.py imports render.engine; planner/beam.py imports wordreel, which pulls in sqlite3, soundfile and stems; vibes.py imports arrange and render.intertwine. So the planner cannot run from song facts alone. Good looks like: a planner core with an import test, taking facts, flags and seam memory as arguments. ADR-0479 phase 4.

2026-12-06: Found settled in triage 2026-12-06: be4aa76b moved the deciding planner into src/selecta/planner_core, which takes facts and flags as arguments and is held to the import rule by tools/planner_core_pure.py and tests/test_planner_core_pure.py. The older src/selecta/planner/ modules that import the renderer are the Desktop path.
