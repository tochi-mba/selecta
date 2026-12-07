---
id: T-20261207-d61b
title: One home each for Python refusals, clocks, digests, finite numbers and count words
area: infra
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 475de7fe6
---

12 refusal builders (_refuse, _refused), 8 _now, about 8 'finite number or None', 5 byte-identical sha256-of-sorted-JSON _hash (hosted_render.py:65, business/horizon.py:47, hosted_paid.py:44, workers/engine_handlers.py:63, workers/engine_studio.py:46), 4 song-count words, 16 one-line flags.on_if_known wrappers. Good: refusals use coded_error.py; three named clocks (engine_store/mixes.py:now SQLite text, lucy/ids.py:now_iso, persistence.wall_clock) each _now calls; the 5 _hash share one stdlib-only function; other canonical-JSON helpers stay with a line naming the stored hash or signature their bytes feed; new homes import only the standard library.

2026-12-07: coded_error.refuse replaces the route refusal builders; sqlite_now, wall_clock and now_or_clock are the named clocks; json_digest.py holds the shared input hash; numbers.py holds finite_or_none, is_finite_number, js_round and songs_word; one-line on_if_known wrappers inlined; canonical-JSON helpers carry a comment naming their hash. planner_core copies left (T-20261207-e848). test_smell_guards, test_cloud_api_import_weight, test_hosted_gateway_contract and the changed modules' tests passed.
