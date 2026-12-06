---
id: T-20261206-e8fd
title: An account switched to On this device with songs still uploaded misses the libraries panel, the cutover note and the one shell's cloud home
area: shell
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06 (T-20261129-5d34)
commit:
---

T-20261129-5d34 made the copy home (CloudApp), the plan cards (Billing sellsLocalFirst), the shell's coexisting (CloudShell, so the songs it keeps play from the cloud library), the Library's long line and Workspace's Upload everything ask the right question for this fourth kind of account: keeps songs in its cloud library (holdsHostedStorage) versus can upload now (isHostedAccount). Three places in UI shell files still ask isHostedAccount where they mean keeps songs: CloudSignedIn.tsx (the How your libraries line up panel, ReconciliationPanel), CloudShellNotices.tsx (the cutover note) and musicHomes.ts musicHomesFor (the one shell's cloud home with device music on). Good: each asks holdsHostedStorage, with a test for an account switched to On this device with songs still uploaded (CloudShell.test.tsx localFirst() with its default 4.2 GB is one; tests meaning a plain local-first account need cloudAccount({ used: 0 })).
