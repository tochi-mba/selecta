---
id: T-20261125-6d59
title: Shared Meter track barely shows on raised cards
area: shell
status: done
priority: normal
who: claude
created: 2026-11-25
source: hosted polish, walkthrough 8.1
commit: 00c79078
---

ui/Meter's .meter-track is --surface-control, which on a --surface-raised card is under 1.5:1 in both themes (the export and analysis bars on the hosted card, and every Meter on a card). The hosted player's bar now uses color-mix(in srgb, var(--border-strong) 75%, var(--border)) (3.2:1 light, 4.5:1 dark). Good: one track token in foundation.css with 3:1 against every surface a Meter sits on.

2026-12-06: 2026-12-06, lane ui: the track is now a 1px outline in a new --edge-track token, color-mix(in srgb, var(--border-strong) 65%, var(--border)), with the surface showing inside. It reaches 3:1 on base, raised, control, overlay and selected in both themes (lowest 3.05, Light on selected); boundary-roles.test.ts checks all five. A filled track dark enough to reach 3:1 would have left the ready and warning fills under 1.5:1 against it in Light, so the outline keeps each fill's own contrast. Seen in headless Edge on the gallery's meters in Dark and Light. The fix went up inside the wip commit 00c79078; tested after it (vitest boundary-roles 9 passed, tsc -b clean). The hosted player's bar the item names is gone.
