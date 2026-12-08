---
id: T-20261207-6bef
title: Pin Ruff in CI and turn on the blind-except, text-SQL and print rules
area: ci
status: done
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: b912be1ab
---

CI runs an unpinned `uvx ruff check .` (.github/workflows/test.yml:129), so a new Ruff release can fail every PR. pyproject selects only E, F, I, UP, B and 14 S rules, so the 140 `noqa: BLE001` and 28 `noqa: S608` silence rules that are off, and nothing stops a new print. Good: Ruff pinned; BLE001, S608 and T20 selected; the 18 bare blind excepts fixed; the 37 prints in src moved to logging, with per-file ignores only for real command-line tools.

2026-12-07: Ruff pinned to 0.17.6 in CI; BLE001, S608 and T20 selected. Two blind excepts narrowed (camelot distance, shared-derivations flag), the other 22 keep a noqa with a reason; every text-built SQL says why no user text reaches it; prints stay only in command-line tools and the dev stack (per-file ignores for audit, ops, devstack, dev_server, tools, scripts, infra, setup_cloud; line noqa in three CLI main functions). None were server prints. ruff check . clean; test_smell_guards, test_file_length, test_cloud_api_import_weight, test_flags and the touched modules' tests passed.
