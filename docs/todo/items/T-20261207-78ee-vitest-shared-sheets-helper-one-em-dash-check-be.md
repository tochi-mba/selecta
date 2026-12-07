---
id: T-20261207-78ee
title: Vitest: shared sheets helper, one em dash check, behaviour tests instead of source-text matches
area: ci
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: d28f65ae4
---

62 vitest files repeat the `const node = (globalThis...).process` preamble though web/src/test/sheets.ts exports fs, readSource and appSource; 15 guards walk the tree themselves; 41 files each check for em dashes; about 35 tests pin source wording rather than behaviour (web/src/s31-0079-08-numbers.test.ts:46, sf0234LiveBudget.test.ts:26, tests/test_cloud_billing_webhooks.py:122, about 20 CSS-regex tests). Good: one helper, one em dash check, each wording test turned into a behaviour test or removed.

2026-12-07: web/src/test/sheets.ts is the one file reader (66 preambles and their tree walks gone); em dashes checked once by overhaulBans.test.ts (web, docs) and new tests/test_no_em_dashes.py (src/selecta), 38 copies removed; 13 wording tests removed where LibraryLx, s3-0064, harmonicMatches and the finishing, mp-0275, mp-0288, polish-p0032 and p0035 browser specs hold the rule; the webhook constant-time test watches hmac.compare_digest. vitest: 89 touched files plus 10 sheets users pass; pytest: the 19 touched files and test_no_em_dashes pass; tsc -b clean
