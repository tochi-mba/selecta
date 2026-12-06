---
id: T-20261206-ad0a
title: One SQL check builder instead of 18 copies of _one_of in the schema modules
area: infra
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

18 schema modules define their own _one_of(column, values) that builds an IN (...) check, in two spellings. Good: one helper in selecta.persistence used by every schema module; migrations keep their own frozen copies, since a migration must not change when a shared helper does; a test that fails on a new copy. The full list is in docs/engineering/code-smell-audit-2026-12.md.
