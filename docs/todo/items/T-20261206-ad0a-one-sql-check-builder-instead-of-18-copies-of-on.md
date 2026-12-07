---
id: T-20261206-ad0a
title: One SQL check builder instead of 18 copies of _one_of in the schema modules
area: infra
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: b2ae2718
---

18 schema modules define their own _one_of(column, values) that builds an IN (...) check, in two spellings. Good: one helper in selecta.persistence used by every schema module; migrations keep their own frozen copies, since a migration must not change when a shared helper does; a test that fails on a new copy. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: persistence.one_of(column, values) builds every schema module's CHECK IN text (ints unquoted, quotes doubled); migrations keep their frozen copies. All 106 CHECK texts and the CREATE TABLE DDL of all tables on SQLite and PostgreSQL are identical before and after, so no migration; tests/test_smell_guards.py fails on a new _one_of.
