---
id: T-20261207-7d93
title: Web: shared request types, error text, abort check and word formatters
area: shell
status: done
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: d895e7aed
---

`type Request` is re-declared 15 times beside api.ts:373 and `type Api` 10 times beside cloud/api.ts:61; `(e as Error).message` is cast 130 times (wrong when a non-Error is thrown); isAbort x6, isQuota x4; m:ss clock x11 beside lib.ts:clock; sizeWords x5 with three outputs; money x3; plural x3 and 52 inline `=== 1 ? '' : 's'` beside ui/format.ts:countOf; random-id fallback x12; BEATMATCH_GAP copies fit.py CLOSE_TEMPO with no drift test. Good: one of each (React-free where dsp/ uses it), the cast banned by the guard, a drift test, and the PR lists every wording that changed.

2026-12-07: Request, Api, MusicSource and Feeling have one home each; errors.ts (errorText, isAbort, isQuota) replaces 130 casts and 16 hand-written lines, with a smellGuards ban on the cast; lib.ts:clock takes a rounding choice and replaces the m:ss copies (h:mm:ss, HH:MM and the ceil countdowns in guest/display/rooms dom stay: they print something else or must not load React); ui/amounts.ts holds one sizeWords and one money; countOf replaces the plural copies and the inline counts that read the same; ids.ts holds randomId, hex and pairKey; median from dsp/analysis/numeric.ts; api.ts:jsonInit replaces 7 init builders; LucySandbox test reads fit.py CLOSE_TEMPO. Commits 42f1d8eb4, 716057123, 7926800e9, e16de236d, 780b23255, d895e7aed. tsc -b, vite build, vitest on every file next to a changed module, guards and goldens passed
