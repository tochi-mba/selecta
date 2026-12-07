---
id: T-20261206-d3db
title: After another tab upgrades a browser database, tell the old tab to reload
area: library
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane library, 2026-12-06
commit:
---

Found writing T-20261124-846a (7a243b7c). When a newer tab upgrades the library index or the mix outbox, the old tab lets go (good: nothing is blocked) and carries on from memory with degraded set. Everything it adds after that (songs imported, mixes made offline) lives only in that tab's memory and is lost when it closes, and only Browser diagnostics shows the degraded state. On versionchange each store should tell the page, and the page should say a newer SelectaDJ is open in another tab and offer Reload, before the member imports or makes anything there. Stores: web/src/media/store.ts (release), web/src/cloud/outbox.ts, cloudUploadJournal.ts, offlineCache.ts, tonalProfiles.ts, uploadKeepStore.ts, artStore.ts, derived.ts. Walk: web/src/media/twoTabsUpgrade.test.ts shows the memory-only writes.
