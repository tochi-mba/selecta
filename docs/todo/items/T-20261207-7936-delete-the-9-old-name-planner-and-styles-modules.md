---
id: T-20261207-7936
title: Delete the 9 old-name planner and styles modules and the kept-importable re-exports
area: infra
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

planner/{arc,beam,fit,memory,moods,vibes}.py and styles/{blend,exits,timing}.py only do `sys.modules[__name__] = <new module>`, so two names exist for one module before any launch; planner_core/choose.py:52, ai/schema.py:17, billing/schema.py:20, arrange.py:26 and studio.py:23 re-export names 'kept importable here'. Nothing pickles a module path. Good: importers and string monkeypatches repointed (test_drafts.py:968, test_first_listen.py:97, test_request_routes.py:236, test_s2_mix_presets.py:80-111, test_cloud_api_import_weight.py:36), tests/test_planner_core_paths.py rewritten, the modules and re-exports deleted.
