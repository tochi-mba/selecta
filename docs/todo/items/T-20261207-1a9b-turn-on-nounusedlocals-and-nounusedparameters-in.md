---
id: T-20261207-1a9b
title: Turn on noUnusedLocals and noUnusedParameters in the web build
area: shell
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 9b5740310
---

web/tsconfig.json sets `strict` only, and the web has no linter, so unused locals and parameters pile up unseen. Good: measure with `tsc --noEmit --noUnusedLocals --noUnusedParameters` after the export clean-up, fix, then add the flags (parameters only if test callbacks do not make it noisy).

2026-12-07: measured after the export clean-up: 15 TS6133 hits, 2 locals (deleted with T-20261207-113e) and 13 parameters; dead parameters removed (speakerWarning kind, joinWith buffer, Overview userId, transitionEditingAvailable prop, test helpers' unused arguments), required positional callback parameters prefixed with an underscore; both flags on in web/tsconfig.json. tsc -b clean; vitest on the 6 guard files and the 17 touched files passed
