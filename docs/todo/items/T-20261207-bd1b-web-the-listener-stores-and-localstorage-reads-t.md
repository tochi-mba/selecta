---
id: T-20261207-bd1b
title: Web: the listener stores and localStorage reads that were not a plain fit for store.ts and storage.ts
area: shell
status: open
priority: later
who: claude
created: 2026-12-07
source: smell audit second pass, lane web-homes, 2026-12-07
commit:
---

T-20261207-a10b moved 31 hand-rolled listener sets to store.ts:changes() and 19 files' try/catch localStorage lines to storage.ts. Left, because each needs a look rather than a pattern swap: 11 listener sets (business/offline/commandQueue.ts, cloud/install.ts, cloud/quietPolls.ts, cloud/stems/engineStore.ts, cloud/welcome/landingFlags.ts, dsp/seamWork.ts, media/serverArt.ts, router.ts, state/jobs.ts, views/exportStore.ts, views/firstListen.ts) use .size, clear(), pass arguments or iterate the set; about 39 files still call localStorage directly in other shapes (multi-line try blocks, JSON parsing, sessionStorage); 18 copies of useSyncExternalStore(onFeelChange, () => feelOn('motion'), () => false) could be rooms/feelHooks.ts:useFeelPart('motion'). Good: each moves to the shared helper, or says in one line why it cannot.
