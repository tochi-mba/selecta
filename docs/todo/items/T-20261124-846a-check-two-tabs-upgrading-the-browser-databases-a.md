---
id: T-20261124-846a
title: Check two tabs upgrading the browser databases at once, in a real browser
area: library
status: open
priority: normal
who: claude
created: 2026-11-24
source: docs/engineering/product-audit.md area F
commit:
---

Three stores now let go on versionchange (dd30659b). Good: after a deploy, two open tabs both carry on without losing the library or the outbox.

2026-12-06: 2026-12-06 lane library: spec and vitest written (7a243b7c). web/src/media/twoTabsUpgrade.test.ts walks the library index and the mix outbox against the repo's fake IndexedDB in its new upgrade mode (the repo has no fake-indexeddb package): the old tab lets go, the new one upgrades unblocked and finds every row, a late old-code open runs from memory. web/e2e-cloud/two-tabs-upgrade.cloud.ts runs the same walk in a real browser with two pages of one context; not run here (no local Playwright). Left open for the lead's real-browser run. Finding filed as T-20261206-d3db: the old tab's later writes are memory only.
