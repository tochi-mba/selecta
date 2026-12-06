---
id: T-20261206-a6ef
title: Merge the 46 duplicated or renamed-copy Python functions the smell scan found
area: infra
status: open
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

Pairs and groups of functions with the same body, or the same body under other names (store_for, insert_ignore, store_of, _section, session_refs and create_*_session in billing, workspace_of and resolve in business content, client_ip, month_bounds, read_object and more). Good: each becomes one shared function, or gets a one-line comment saying why the two must differ; behaviour unchanged and the covering tests pass. The full list is in docs/engineering/code-smell-audit-2026-12.md.
