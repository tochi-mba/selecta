---
id: T-20261206-02d4
title: Per-account device, room and Lucy model limits
area: admin
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

T-20261124-22ca built one account's own storage and allowance numbers (admin.account_limits; Lucy's allowance already has its per-account factor). Three of the title's limits are left: devices (Plan.devices_signed_in and devices_playing are read only by Lucy's facts, so nothing enforces a device count yet; build the enforcement first), rooms (rooms/tiers.py reads Plan.rooms; an account's own guests and hours would go through account_limits.own_limit there) and Lucy's model tier (Plan.lucy_capability, read in the Lucy routing). Good: each becomes a kind in admin/account_limits.KINDS with its reader wired, and the customer page shows it.
