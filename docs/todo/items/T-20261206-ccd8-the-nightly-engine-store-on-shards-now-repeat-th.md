---
id: T-20261206-ccd8
title: The nightly 'engine store on' shards now repeat the default; run them with the store off
area: storage
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane flagproof, 2026-12-06
commit:
---

core.engine_store has been on by default since 6 Dec 2026 (T-20261206-2036), so .github/workflows/nightly.yml's python-store-on job (SELECTA_TEST_ENGINE_STORE=1, tests/engine_store_on.py) runs what every pull request already runs, and nothing runs the whole suite on the old path that a person who turns the flag off still uses. Good: the plugin takes SELECTA_TEST_ENGINE_STORE=off to add -core.engine_store after each test's own setting (unless the test names the flag), and the nightly job runs that, renamed 'engine store off'.
