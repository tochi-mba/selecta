---
id: T-20261206-a6ef
title: Merge the 46 duplicated or renamed-copy Python functions the smell scan found
area: infra
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

Pairs and groups of functions with the same body, or the same body under other names (store_for, insert_ignore, store_of, _section, session_refs and create_*_session in billing, workspace_of and resolve in business content, client_ip, month_bounds, read_object and more). Good: each becomes one shared function, or gets a one-line comment saying why the two must differ; behaviour unchanged and the covering tests pass. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: Lane Infra: the client_ip pair is one function in 0a58a31e: src/selecta/ratelimit.py and src/selecta/rooms/api_common.py (and business/rooms through it) use selecta.visitor_address.client_ip, and routes/business_kiosk.py's own socket-peer read uses it too. billing/api.py still reads request.client.host for a consent hash, filed as T-20261206-e413; tests/test_visitor_address.py checks no other module reads the socket peer.
