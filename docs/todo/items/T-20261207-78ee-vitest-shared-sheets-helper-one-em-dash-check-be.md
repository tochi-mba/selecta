---
id: T-20261207-78ee
title: Vitest: shared sheets helper, one em dash check, behaviour tests instead of source-text matches
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

62 vitest files repeat the `const node = (globalThis...).process` preamble though web/src/test/sheets.ts exports fs, readSource and appSource; 15 guards walk the tree themselves; 41 files each check for em dashes; about 35 tests pin source wording rather than behaviour (web/src/s31-0079-08-numbers.test.ts:46, sf0234LiveBudget.test.ts:26, tests/test_cloud_billing_webhooks.py:122, about 20 CSS-regex tests). Good: one helper, one em dash check, each wording test turned into a behaviour test or removed.
