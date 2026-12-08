---
id: T-20261207-c257
title: Fold the two CSS ownership pages and their twin register tests into one
area: shell
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane docs, 2026-12-07
commit: cac579e42
---

docs/adr/completion/css-ownership.md (the selector register) and docs/engineering/css-ownership.md (load order, layout rules, !important exceptions) are both read by path: the first by web/src/styles/css-ownership.test.ts and web/src/styles/mp-css-register.test.ts, the second by sfCascadeRatchet.test.ts and uf-cascade.test.ts. css-ownership.test.ts and mp-css-register.test.ts are near copies of each other (same checks, comment and variable names differ). Good: one register test, and one CSS ownership page with the tests reading its sections, the other page a pointer.

2026-12-07: docs/engineering/css-ownership.md folded into docs/adr/completion/css-ownership.md (now a pointer page); one load order table and one table of component-loaded sheets; mp-css-register.test.ts (a copy) removed; css-ownership, uf-cascade, sfCascadeRatchet, scope-collisions and layoutRules vitest 29/29 passed, tsc -b clean, tests/test_docs_paths.py passed
