---
id: T-20261207-c257
title: Fold the two CSS ownership pages and their twin register tests into one
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane docs, 2026-12-07
commit:
---

docs/adr/completion/css-ownership.md (the selector register) and docs/engineering/css-ownership.md (load order, layout rules, !important exceptions) are both read by path: the first by web/src/styles/css-ownership.test.ts and web/src/styles/mp-css-register.test.ts, the second by sfCascadeRatchet.test.ts and uf-cascade.test.ts. css-ownership.test.ts and mp-css-register.test.ts are near copies of each other (same checks, comment and variable names differ). Good: one register test, and one CSS ownership page with the tests reading its sections, the other page a pointer.
