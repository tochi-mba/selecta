---
id: T-20261207-d4c1
title: Repoint the last 'stays importable from here' re-exports to the planner core
area: infra
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane C1, 2026-12-07
commit:
---

T-20261207-7936 removed the nine alias modules and five re-exports it named. Seven modules still re-export planner-core names 'so they stay importable from here': planner/choose.py (its whole __all__ list, about 30 names, with many importers and monkeypatches of selecta.planner.choose), planner/wordreel.py, styles/wordplay.py (felt_bpm, pulse), lyrics/lrclib.py (clean_artist), analysis/vocal_sense.py (sense_on), seam_kinds.py (MOVE_FLAGS, STUDIO_SESSION, move_on, NEAR_MISS) and audit/checks.py (harmony names). tests/test_planner_core_paths.py PARTS lists them. Good: each importer imports from selecta.planner_core directly, monkeypatches name the module whose function reads the name, the re-exports and their PARTS rows are gone, and planner output is unchanged (tests/test_dj_craft_foundation.py).
