---
id: T-20261207-3e92
title: TypedDicts for the Python payload shapes three or more modules share
area: infra
status: open
priority: later
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

dict[str, Any] appears 1,581 times and `: Any` 763, so shared payloads have no checked shape. Good: a TypedDict for each shape three or more modules pass between them; one-module dicts stay.
