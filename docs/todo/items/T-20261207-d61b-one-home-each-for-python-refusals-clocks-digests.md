---
id: T-20261207-d61b
title: One home each for Python refusals, clocks, digests, finite numbers and count words
area: infra
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

12 refusal builders (_refuse, _refused), 8 _now, about 8 'finite number or None', 5 byte-identical sha256-of-sorted-JSON _hash (hosted_render.py:65, business/horizon.py:47, hosted_paid.py:44, workers/engine_handlers.py:63, workers/engine_studio.py:46), 4 song-count words, 16 one-line flags.on_if_known wrappers. Good: refusals use coded_error.py; three named clocks (engine_store/mixes.py:now SQLite text, lucy/ids.py:now_iso, persistence.wall_clock) each _now calls; the 5 _hash share one stdlib-only function; other canonical-JSON helpers stay with a line naming the stored hash or signature their bytes feed; new homes import only the standard library.
