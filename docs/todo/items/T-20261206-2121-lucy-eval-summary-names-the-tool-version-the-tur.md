---
id: T-20261206-2121
title: Lucy eval summary names the tool version the turns pinned
area: lucy
status: open
priority: normal
who: claude
created: 2026-12-06
source: CI on PR #237, 6 Dec 2026
commit:
---

tools/lucy_eval.py path_versions() works out the summary's tool_schema_version without lucy.actions_own, so with that flag on (default since 6 Dec) the summary names plans-<plain> while every turn pinned the actions binding, and versions_seen disagrees with it. tests/test_lucy_eval_runner.py pins the flag off for now. Good: the summary uses the same inputs as cloud_weft's turn versions (actions, account), and the test runs with the flag at its default.
