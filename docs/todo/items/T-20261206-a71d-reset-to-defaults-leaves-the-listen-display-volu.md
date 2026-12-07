---
id: T-20261206-a71d
title: Reset to defaults leaves the Listen display, volume, inspector width, energy overview and mix length; unsent desktop Lucy text outlives its conversation
area: local-app
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

Found reviewing browser storage keys (T-20261124-82ff). Settings' Reset to defaults (web/src/state/prefs.ts resetPrefs) clears selecta.prefs only, so selecta.listen, selecta.sound, selecta.inspectorWidth, selecta.energyOverview and selecta.mixLength keep the old choices. And selecta.lucy.unsent.<conversation> (web/src/lucy/unsent.ts) stays in the browser after the conversation is deleted. Good looks like: Reset to defaults names and resets those device choices too (or the Settings page says which it leaves), and deleting a Lucy conversation forgets its unsent text.
