---
id: T-20261130-78ca
title: A signed-in member downloads the editor and every account page before the first page opens
area: shell
status: open
priority: normal
who: claude
created: 2026-11-30
source: web optimisation sweep 2026-11-30 (branch perf/sweep-web)
commit:
---

After the sign-in page was split off, what a signed-in member needs for the first page is 1,973 KB of JavaScript (652 KB gzip) in 53 files (vite build --manifest, static closure of the entry, CloudRoot and CloudSignedIn). It is a long tail of mid-size modules, no single large one. Two pieces can come later, sized by cutting them from the module graph (rendered bytes before minifying, of 3,124 KB): the mix editor and My Mixes (views/Mix.tsx, views/MyMixes.tsx, imported by cloud/CloudShellPages.tsx and cloud/AccountDrafts.tsx) are about 260 KB, 8%; the account places behind More (Billing, AccountData, AccountPage, RoomPanel, DevicesPanel, Uploads and the upload page, built as elements in cloud/CloudSignedIn.tsx) are about 250 KB, 8%. The local app already loads the editor, My Mixes, Discover and Workspace as their own chunks and warms them when idle (routeChunks.ts, and router.ts waits on routeReady for the page transition). Good looks like: the Cloud shell uses the same lazy pages and warm-up for the editor and My Mixes, and the account places load with lazyPage when More opens one, each under a Suspense with the page's own skeleton. Listen (views/Now.tsx, about 110 KB) stays in the first download by design. Not done in the sweep because CloudShell.test.tsx and oneShell.test.tsx open those pages and expect them at once.

2026-12-06: Triage 2026-12-06: a build splitting change; nothing here needs the owner.
