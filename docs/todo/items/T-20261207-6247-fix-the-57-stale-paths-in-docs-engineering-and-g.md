---
id: T-20261207-6247
title: Fix the 57 stale paths in docs/engineering and guard them
area: docs
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

57 of 1,996 backticked paths in docs/engineering name files that no longer exist (for example cloud-media-contexts.md:13-39, product-audit.md:146). Good: each fixed or removed, and tests/test_docs_paths.py failing on a backticked repo path there that does not exist.
