---
id: T-20261207-7d93
title: Web: shared request types, error text, abort check and word formatters
area: shell
status: open
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

`type Request` is re-declared 15 times beside api.ts:373 and `type Api` 10 times beside cloud/api.ts:61; `(e as Error).message` is cast 130 times (wrong when a non-Error is thrown); isAbort x6, isQuota x4; m:ss clock x11 beside lib.ts:clock; sizeWords x5 with three outputs; money x3; plural x3 and 52 inline `=== 1 ? '' : 's'` beside ui/format.ts:countOf; random-id fallback x12; BEATMATCH_GAP copies fit.py CLOSE_TEMPO with no drift test. Good: one of each (React-free where dsp/ uses it), the cast banned by the guard, a drift test, and the PR lists every wording that changed.
