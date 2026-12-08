---
id: T-20261207-43cf
title: Pytest scaffolding once: home, client, engine, clock and song helpers in shared modules
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

The home fixture is written 19 times (the same 3 lines 14 times), `TestClient(create_app(...))` 83 times in 58 files, class Clock 11 times, the _song family 69 times; 197 imports pull helpers from other test_* modules (with noqa F811 headers); tests call other tests (tests/test_business_content.py:67-84) and tests/test_cloud_business_edges_postgres.py star-imports them, so some run three times. Good: shared fixtures in conftest.py and plain helpers in tests/support/, no test imports another test module.
