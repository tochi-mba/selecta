---
id: T-20261206-e698
title: One flag helper instead of 28 copies of 'flag on, unknown means off'
area: infra
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

28 module functions (enabled, on, _on, _flag_on, pause_on and others) repeat the same body: import flags, return flags.on(id), treat KeyError as off. Good: one helper in selecta.flags (for example flags.on_or_off(id)), every copy calling it or replaced by it, and a test that fails when a module writes its own. The full list is in docs/engineering/code-smell-audit-2026-12.md.
