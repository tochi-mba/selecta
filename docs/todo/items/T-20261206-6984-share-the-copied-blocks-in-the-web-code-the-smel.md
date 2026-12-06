---
id: T-20261206-6984
title: Share the copied blocks in the web code the smell scan found
area: shell
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: 28bd1255
---

35 pairs of web files share copied 80-token blocks (business/shell/pages.tsx with cloud/CloudSignedIn.tsx, media/derived.ts with media/store.ts, importer.ts with journalledImport.ts, readiness.ts with workState.ts, uploadKeep with uploadRun, deviceMusicRequest with deviceMusicRequests and others), and lucy/types.ts has a payload typed any. Good: a shared module where the copies mean the same thing, a reason where they do not, and a real type for the payload. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: Copies that mean the same thing now share one home: shell/ShortcutsDialog.tsx, windowPlayback and isRefusal in dsp/stemMoves/types.ts, and EventPayload for lucy payload (07b93092); business/components/LoadFailed.tsx (275e0904); media/idb.ts and uploadHandles waitingToRead/takeReadBack (51c59df9); random.ts and views/Links usePairsInLine (28bd1255). Every other pair is recorded in docs/engineering/code-smell-audit-2026-12.md with why it stays (data tables, the lazy-page idiom, the two import paths). tsc -b clean; vitest passed: App -t shortcut, serverFree, stemMoves, stemSchedule, lucy reducer and planPath, business ContentTools, RoomSettings, VenueActivity, media store and artStore, importer, journalledImport, uploadKeep, uploadResume, uploadRun, Links, BrowserHarmonicMatches, deviceMusicDiscoveries, listening-room session, importBoundaries, kioskModules.
