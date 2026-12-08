---
id: T-20261207-a10b
title: Web: one store helper, one IndexedDB opener, one storage helper, one load hook
area: shell
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 5dad2be57
---

About 65 files hand-roll `new Set<() => void>()` listener stores; openDb x5; localStorage read directly in 58 files and the device-id key built in 10; three load hooks (admin/parts.tsx:87, business/venue/useVenue.ts:62, state/async.ts:useLoaded used only by tests); four 'load failed, retry' components; 18 effects that only copy a prop into state. Good: one React-free store with one useSyncExternalStore hook, one open wrapper in media/idb.ts (names, versions and stores unchanged), one storage helper the side-effect register test knows, one load hook, one load-failed component, derived values computed in render.

2026-12-07: store.ts (changes, observable) replaces dsp/stems/observable.ts and 31 hand-rolled listener sets, read with state/useObservable.ts; media/idb.ts:openDatabase replaces five opens with names, versions and stores unchanged; storage.ts (readLocal, writeLocal, removeLocal, deviceKey, thisDeviceId) replaces 19 files' localStorage lines and the device key built in 10, and test_ex_0114_side_effect_map.py reads the helpers' keys; admin Failure folds into admin/ui.tsx:Problem; six prop-reset effects run during render. Commits 780b23255, d895e7aed, 79a5e4335, 88dc0ee1f, 5dad2be57. tsc -b, vitest next to every changed module, smellGuards and the side-effect map pytest passed. The load hooks and the remaining load-failed notes are T-20261207-973b; the stores and storage reads that were not a plain fit are T-20261207-bd1b
