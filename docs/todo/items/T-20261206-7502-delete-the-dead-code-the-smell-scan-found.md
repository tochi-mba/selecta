---
id: T-20261206-7502
title: Delete the dead code the smell scan found
area: shell
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

38 web exports no file uses, 5 Python functions nothing calls, and 128 exports in production web modules that only tests use. Good: the unused ones deleted; each test-only one deleted with its test, or moved into a test helper file; tsc, vitest and the Python tests that covered them pass. The full list is in docs/engineering/code-smell-audit-2026-12.md.
