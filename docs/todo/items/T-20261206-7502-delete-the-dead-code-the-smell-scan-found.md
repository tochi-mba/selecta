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

2026-12-06, progress (lane smells-web): 32 of 38 unused web exports, the 5 Python functions and 27 unused imports and locals deleted (f7091d9a); test-only product helpers (a2779720, dafb7618) deleted with their tests or moved into test support, isRefusal and isBusinessPricingPath now used by the product. Left with reasons: test support files, state seams that reset or read module state, registers only tests read, the repair JSON codec halves, the cloud-only feature (T-20261206-1191) and ADR-cited modules (T-20261206-9028). Still to do last, after the Library lane: the six upload and import exports and uploadRunEngine's two unused imports.
