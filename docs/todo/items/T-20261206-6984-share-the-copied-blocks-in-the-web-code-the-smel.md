---
id: T-20261206-6984
title: Share the copied blocks in the web code the smell scan found
area: shell
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

35 pairs of web files share copied 80-token blocks (business/shell/pages.tsx with cloud/CloudSignedIn.tsx, media/derived.ts with media/store.ts, importer.ts with journalledImport.ts, readiness.ts with workState.ts, uploadKeep with uploadRun, deviceMusicRequest with deviceMusicRequests and others), and lucy/types.ts has a payload typed any. Good: a shared module where the copies mean the same thing, a reason where they do not, and a real type for the payload. The full list is in docs/engineering/code-smell-audit-2026-12.md.
