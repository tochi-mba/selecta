---
id: T-20261129-1672
title: Engineering inventories still name web files that were removed
area: docs
status: done
priority: later
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 1b12e940
---

docs/engineering/css-ownership.md lines 74 to 75 list venueops/staffDashboard.css, venueops/StaffDashboard.tsx, autopilot/autopilot.css and autopilot/VenueSetup.tsx, and docs/engineering/motion-inventory.md lines 139 and 153 name venueops sheets. web/src/venueops and web/src/autopilot no longer exist (removed with the dead prototypes, PR #178). web/src/styles/css-ownership.test.ts reads docs/adr/completion/css-ownership.md, so check which of the two registers is the live one, and remove the rows or the duplicate file. web/src/styles/motion-tokens.test.ts reads motion-inventory.md, so run it after the edit.

2026-11-29: Both registers are read by tests, so both stay; the autopilot and venueops rows are gone from both and from motion-inventory.md.
