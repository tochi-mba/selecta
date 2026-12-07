---
id: T-20261207-0dbb
title: Lower the copied-body guard to short functions and merge the 5 renamed copies
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

tests/test_smell_guards.py ignores bodies under 4 lines, letting 40 groups (116 defs) of short identical module-level functions through; tools/smell_scan.py still finds 5 renamed-copy groups (business/venues.py:_venue and business/zones.py:_zone, lucy/conversations.py:_message and lucy/events.py:_shape, billing/lucy_packs.py:catalogue and billing/offers.py:offer_prices, business/orgs.py:_org and mix.py:_as_saved, library/moved.py:_holders and library/scan.py:_music_choices). Good: the floor drops to 1 line for module-level functions, skipping trivial bodies and every *migrations* folder; each group shared or kept with a reason.
