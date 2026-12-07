---
id: T-20261207-a40c
title: Web catches that turn a server error into null report it
area: shell
status: done
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 656baab60
---

139 web catch blocks only return a default; about 4 in 10 sampled hide a server error (cloud/accountIdeas.ts:59, cloud/accountSuggest.ts:43, cloud/accountPlacements.ts:79, cloud/accountOrder.ts:119). Good: each reports the failure or says why ignoring it is right, starting with those four.

2026-12-07: errors.warnFailed (uses errorText; aborts stay quiet) reports the failure in accountIdeas (both), accountSuggest, accountPlacements, accountOrder, and from a sample of the rest seamReports, songLength, media/tagFill and devices/zonePlayback; defaults unchanged. Left on purpose: connection probe, lock and battery reads, staleBuild, kiosk checkPin. Passed: tsc -b; vitest for the touched modules plus smellGuards, singleOwner, overhaulBans, errors.
