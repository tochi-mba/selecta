---
id: T-20261124-82ff
title: Review every browser storage key one by one for its default and scope
area: docs
status: done
priority: later
who: claude
created: 2026-11-24
source: docs/engineering/product-audit.md area K
commit: 11c8d6c9
---

studio, listen, inspector width, recent draft, unsent Lucy text and the rest: one source per default, the right scope (device or account), and a Reset where it matters.

2026-12-06: Every key in the side-effect map read for its default's source, its scope and its reset; the review is written under the table. Fixed: the dash-named selecta-requests:, selecta-requests-room: and selecta-mix-feel: keys now go with Clear everything and with forgetting their workspace (deviceData.ts), and selecta.recentDraft has one name (Mix.tsx exports it). Filed T-20261206-a71d for Reset to defaults not covering the Listen display, volume, inspector width, energy overview and mix length, and unsent desktop Lucy text outliving its conversation. accountSwitch.test.ts and the side-effect map test passed. Final commit 11c8d6c9.
