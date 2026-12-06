---
id: T-20261125-8d56
title: Docs and code disagree on FLAC export in the browser
area: docs
status: done
priority: normal
who: claude
created: 2026-11-25
source: ADR-0479 and the owner's plan approval, 2026-11-25
commit: 072b1daf
---

ADR-0457 says FLAC waits for a vetted encoder; web/src/engine/flac.ts flacSupported() answers supported. Good looks like: one of them is corrected, with a test for the other.

2026-12-06: Found settled in triage 2026-12-06: ADR-0457 now says FLAC comes from SelectaDJ's own TypeScript encoder (web/src/engine/flac.ts), matching the code; web/src/engine/flac.test.ts covers it.
