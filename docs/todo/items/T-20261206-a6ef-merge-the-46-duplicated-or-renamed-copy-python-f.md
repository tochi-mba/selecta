---
id: T-20261206-a6ef
title: Merge the 46 duplicated or renamed-copy Python functions the smell scan found
area: infra
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: 8da047fa
---

Pairs and groups of functions with the same body, or the same body under other names (store_for, insert_ignore, store_of, _section, session_refs and create_*_session in billing, workspace_of and resolve in business content, client_ip, month_bounds, read_object and more). Good: each becomes one shared function, or gets a one-line comment saying why the two must differ; behaviour unchanged and the covering tests pass. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: Lane Infra: the client_ip pair is one function in 0a58a31e: src/selecta/ratelimit.py and src/selecta/rooms/api_common.py (and business/rooms through it) use selecta.visitor_address.client_ip, and routes/business_kiosk.py's own socket-peer read uses it too. billing/api.py still reads request.client.host for a consent hash, filed as T-20261206-e413; tests/test_visitor_address.py checks no other module reads the socket peer.

2026-12-06: All 46 groups handled: 42 merged into one shared function (persistence, identity.route_access, coded_error, route_answers, keyed_locks, storage.objects, admin.read_models, stripe_sync and more); 4 renamed copies (venues/zones, conversations/events, orgs/mix, lucy_packs/offers) keep their own fields or settings with a comment. Real bug fixed: song_audio and local_media.links lost their per-name locks at once (tests/test_keyed_locks.py). Covering route, tenant, authz, billing, storage and admin tests pass; the smell scan finds 0 exact copies.
