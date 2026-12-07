---
id: T-20261207-7936
title: Delete the 9 old-name planner and styles modules and the kept-importable re-exports
area: infra
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 7f38e747d
---

planner/{arc,beam,fit,memory,moods,vibes}.py and styles/{blend,exits,timing}.py only do `sys.modules[__name__] = <new module>`, so two names exist for one module before any launch; planner_core/choose.py:52, ai/schema.py:17, billing/schema.py:20, arrange.py:26 and studio.py:23 re-export names 'kept importable here'. Nothing pickles a module path. Good: importers and string monkeypatches repointed (test_drafts.py:968, test_first_listen.py:97, test_request_routes.py:236, test_s2_mix_presets.py:80-111, test_cloud_api_import_weight.py:36), tests/test_planner_core_paths.py rewritten, the modules and re-exports deleted.

2026-12-07: Importers, string monkeypatches and source paths repointed to planner_core and planner_core.recipes; the 9 alias modules deleted; insert_ignore from persistence; arrange/studio/planner_core.choose/styles re-exports deleted; web shims visualizer/features.ts and source.ts and the 5 old-path re-exports deleted, importers repointed. test_planner_core_paths checks the old paths are gone. Passed: test_planner_core_paths, test_smell_guards, test_planner_core_pure, test_acceptance_ledger, test_cloud_api_import_weight, test_first_listen, test_request_routes, test_drafts, test_dj_craft_foundation, tsc -b, 41 vitest files. test_s2_mix_presets ran past 10 minutes here (as on the parent commit); CI runs it. Seven more re-export layers filed as T-20261207-d4c1.
