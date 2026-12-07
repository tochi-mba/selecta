---
id: T-20261207-113e
title: Drop export from the 991 web names only their own file uses
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

991 exports in web/src are used only inside their own file, so readers cannot tell the module's real surface. Exports only tests use stay (they are deliberate). Good: `export` removed from each, `tsc -b` clean, and web/src/smellGuards.test.ts failing on a new one.
