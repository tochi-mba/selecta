---
id: T-20261207-6bef
title: Pin Ruff in CI and turn on the blind-except, text-SQL and print rules
area: ci
status: open
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

CI runs an unpinned `uvx ruff check .` (.github/workflows/test.yml:129), so a new Ruff release can fail every PR. pyproject selects only E, F, I, UP, B and 14 S rules, so the 140 `noqa: BLE001` and 28 `noqa: S608` silence rules that are off, and nothing stops a new print. Good: Ruff pinned; BLE001, S608 and T20 selected; the 18 bare blind excepts fixed; the 37 prints in src moved to logging, with per-file ignores only for real command-line tools.
