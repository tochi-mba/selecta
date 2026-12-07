---
id: T-20261206-5b51
title: One insert-or-ignore helper instead of three
area: infra
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane smells-py, 2026-12-06
commit:
---

persistence.insert_ignore (ai and billing tables) answers whether a row went in, read from RETURNING; usage/schema.py insert_ignore and work/sql.py insert_ignore run ON CONFLICT DO NOTHING without RETURNING and answer nothing, each through its own _insert dialect switch. Good: one helper in selecta.persistence (an option to skip RETURNING if a table has no primary key), the usage and work modules calling it, with their tests passing on SQLite and PostgreSQL.
