---
id: T-20261206-e698
title: One flag helper instead of 28 copies of 'flag on, unknown means off'
area: infra
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: b2ae2718
---

28 module functions (enabled, on, _on, _flag_on, pause_on and others) repeat the same body: import flags, return flags.on(id), treat KeyError as off. Good: one helper in selecta.flags (for example flags.on_or_off(id)), every copy calling it or replaced by it, and a test that fails when a module writes its own. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: flags.on_if_known(flag_id, build_only=False) is the one home of unknown means off; every copy calls it (the admin lane did its own four, the last pass in b2ae2718 did billing, the rate limiter and storage); helper names kept, lazy imports kept lazy; lucy/cloud_cansee, admin/hosted_status, storage/upload_checks' loop and work/ports differ on purpose and say so. tests/test_flags.py and tests/test_smell_guards.py pass.
