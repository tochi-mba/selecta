---
id: T-20261207-a10b
title: Web: one store helper, one IndexedDB opener, one storage helper, one load hook
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

About 65 files hand-roll `new Set<() => void>()` listener stores; openDb x5; localStorage read directly in 58 files and the device-id key built in 10; three load hooks (admin/parts.tsx:87, business/venue/useVenue.ts:62, state/async.ts:useLoaded used only by tests); four 'load failed, retry' components; 18 effects that only copy a prop into state. Good: one React-free store with one useSyncExternalStore hook, one open wrapper in media/idb.ts (names, versions and stores unchanged), one storage helper the side-effect register test knows, one load hook, one load-failed component, derived values computed in render.
