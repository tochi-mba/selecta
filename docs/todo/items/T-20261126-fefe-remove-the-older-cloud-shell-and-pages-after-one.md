---
id: T-20261126-fefe
title: Remove the older Cloud shell and pages after one release with cloud.one_shell on
area: shell
status: open
priority: normal
who: claude
created: 2026-11-26
source: two-places plan phase 8 (cloud.one_shell), docs/engineering/cloud-library-walkthrough.md section 15
commit:
---

With cloud.one_shell on, every Cloud account opens CloudShell (an account with no music on its devices gets the cloud-only profile), so the older Cloud frames and pages are used only with the flag off. After one release with cloud.one_shell on for every account and no rollback, remove them in one change: web/src/cloud/HostedShell.tsx and its test; the legacy side rail in web/src/cloud/CloudApp.tsx (the cloud-shell aside, Overview, RoomsCard, pageFor, PATHS, LABELS, TITLES, dockPage, choosePage, the legacy deleteDialog) and web/src/cloud/CloudRailFeel.tsx; web/src/cloud/Library.tsx (LibraryPanel); web/src/cloud/MakeCloudMix.tsx; web/src/rooms/CloudListen.tsx; web/src/cloud/hosted/HostedMix.tsx, HostedMakeAMix.tsx and hostedMix.css (footerWords moves out of hostedWords.ts first); web/src/cloud/useCloudPlayer.ts, web/src/cloud/CloudTransportDock.tsx and web/src/cloud/cloudCatalogue.ts if nothing else imports it; web/src/cloud/hosted/timelinePlayer.ts, partReader.ts and flacFrames.ts once cloudMediaContexts.ts and state/pollingPolicy.ts no longer import them; the HostedShell branch in CloudApp, NOT_IN_HOSTED, and the cloud.hosted_shell flag with its rules; web/e2e-cloud/hosted-shell.cloud.ts. Then cloud.local_first stops choosing a frame at all (it only says whether the account has music on its devices), and the glossary's kept identifiers for these files go. Good looks like: one Cloud shell and one player in web/src/cloud, the e2e flag sweep green, and no test or doc naming a removed file.

2026-11-29: `cloud.one_shell` and `library.places` now default on (docs/engineering/cloud-library-walkthrough.md section 15.1). The one release this item waits for starts when that build is deployed; nothing was removed from the older pages, which are the way back (`-cloud.one_shell`, or a rule). Add to the removal when it happens: `cloud.one_mixer` and its branch in web/src/cloud/CloudShellPages.tsx (the one shell gives every account the shared mixer, so the flag only matters with `cloud.one_shell` off), and the `-cloud.one_shell` in tests/e2e_cloud_server.py with the specs that walk the older pages.

2026-12-06: Triage 2026-12-06: mostly done by c1c56d7b (2026-11-29, Wave A): it deleted HostedShell, MakeCloudMix, CloudRailFeel, the legacy Library, CloudTransportDock, rooms/CloudListen, HostedMix, HostedMakeAMix and timelinePlayer and simplified CloudApp. Still to remove: web/src/cloud/useCloudPlayer.ts, the cloud.hosted_shell flag (src/selecta/flags/cloud.json:321), the cloud.one_mixer branch and the -cloud.one_shell rule in tests/e2e_cloud_server.py. Check the list in this item against the tree before finishing.

2026-12-06: lane ui: T-20261126-73f9 (18062085) removed useCloudPlayer.ts, cloudCatalogue.ts, hosted/partReader.ts and flacFrames.ts, and every read of cloud.one_mixer. Still for this item: the cloud.hosted_shell and cloud.one_shell flags with the -cloud.one_shell rule in tests/e2e_cloud_server.py; cloud.one_mixer's entry in src/selecta/flags/cloud.json (unread now; regenerate docs/flags.md with it) and web/e2e-cloud/local-first-mixes.cloud.ts:91, which still names it; and the docstrings of src/selecta/workers/export_join.py and tests/test_hosted_export_join.py, which cite the removed timelinePlayer.ts and partReader.ts as where the cut and level arithmetic came from (the arithmetic still holds).
