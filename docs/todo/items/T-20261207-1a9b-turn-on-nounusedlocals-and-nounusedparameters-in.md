---
id: T-20261207-1a9b
title: Turn on noUnusedLocals and noUnusedParameters in the web build
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

web/tsconfig.json sets `strict` only, and the web has no linter, so unused locals and parameters pile up unseen. Good: measure with `tsc --noEmit --noUnusedLocals --noUnusedParameters` after the export clean-up, fix, then add the flags (parameters only if test callbacks do not make it noisy).
