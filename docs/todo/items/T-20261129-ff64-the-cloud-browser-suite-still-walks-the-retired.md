---
id: T-20261129-ff64
title: The Cloud browser suite still walks the retired Cloud pages, so Cloud E2E is red
area: ci
status: open
priority: now
who: claude
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green), run 46317882970
commit:
---

Main retired the older Cloud pages (c1c56d7b) without moving web/e2e-cloud to the one shell. Nobody saw it because the browser jobs only start when the web job is green, and it was red. On fix/ci-green the web job is green, so Cloud E2E runs, and verify needs both of its shards.

Run 46317882970 (commit eb11244b): both shards were cut off at their 30 minute limit, so no error text was printed, only which cases failed. Shard 1: 26 passed, 31 failed. Shard 2: 44 passed, 19 failed. Cases that fail are tried twice and wait 20 seconds each time, which is what uses up the 30 minutes.

Done on fix/ci-green, each run against a local server (the last three after that run): the shared sign-in and Staff console helpers (cloud.ts), bf-accessibility (9 of 9), admin (3 of 3), billing (3 of 3), local-first-shell (5 of 5).

Still failing in that run, by file:

- flags.cloud.ts: the whole cloud flag sweep (about 20 cases: "with X off for one account, the cloud pages it was on still hold together", the defaults case, the every-feature-off case, the labs case). Its table names "Your library" and the older rail.
- apa-cloud-audio-owner.cloud.ts (4): the retired Library player and Listen page (AV-0419-02 to 05). The feature's unit tests went with the pages.
- live.cloud.ts (4), layout-sweep.cloud.ts (4), layout-sweep-states.cloud.ts (4), layout-sweep-sites.cloud.ts (3), local-first-library.cloud.ts (2), engine-truth.cloud.ts (2), guest.cloud.ts (1), display.cloud.ts (1), business.cloud.ts (1).
- admin-flags.cloud.ts (1): its customer now watches /rooms (changed on fix/ci-green), then the case timed out reading the account on a local SQLite server, so it is not confirmed.
- bf-accessibility "the staff console pages pass WCAG AA" failed in that run though it passes locally (2.4 minutes): look at it first once a shard prints its errors.
- Not reached before the cut, and naming the retired rail ("Cloud workspace"), "Your library", "Upload tracks" or cloud.hosted_shell: sign-in.cloud.ts, storage.cloud.ts, bf-overhaul-captures.cloud.ts, sweepMembers.ts.

tests/e2e_cloud_server.py still turns cloud.one_shell, cloud.hosted_shell and cloud.local_first off "so the older specs keep their pages".

Good: every spec walks the shared shell (cloud only, or with music on this device); specs for pages that no longer exist are removed with a note of what replaced them; the server's flag comment is true; both Cloud E2E shards finish green inside 30 minutes.

One spec file at a time: cd web, then SELECTA_PYTHON=<full Windows path to .venv python.exe> SELECTA_CLOUD_E2E_PORT=8826 node_modules/.bin/playwright test -c playwright.cloud.config.ts e2e-cloud/<file>. About two minutes for the two builds, then the cases. A failed case leaves its page as text in web/test-results/cloud/<case>/error-context.md.

2026-12-06: PR #238's run 47611228153 (fc99d156, 6 Dec) reached Cloud E2E for the first time on that branch: both shards hit the 30 minute limit, with 61 and 43 failing cases (retries counted; the Playwright summary never printed). Run alone, admin.cloud.ts 'an Owner walks through the console pages' fails only because the console now lists Service health and Catalogue covers, pages added on main before that branch (8d8073e7, 66d1c7fb), so at least part of the red is spec drift from main. Good: the same as above, then each remaining Cloud spec decided against the page as it is.

2026-12-06, lane ci, in progress: tests/e2e_cloud_server.py no longer turns cloud.one_shell, cloud.hosted_shell or cloud.local_first off, so every test person gets a default build's answer and the shared shell (the server comment says so; 75f13c72). Pass here, one file at a time: admin.cloud.ts 3 of 3 (console now lists Service health, 8d8073e7, and Catalogue covers, 66d1c7fb), local-first-shell.cloud.ts 5 of 5 (110ba1c0), one-shell.cloud.ts 3 of 3 (23d41ca0). Trap found: run the Cloud specs with PYTHONPATH=<worktree>/src, or the test server imports the main checkout's selecta through the venv's editable install and fails in ways the branch never would (here /test/seed 500, proxies.PLAYBACK_RATE). Not reached yet: apa-cloud-audio-owner (its Library player and 'Cloud workspace' nav were retired in c1c56d7b, so AV-0419-02 and -03 look like removals; -04 and -05 use Listen's Play here and need a run), flags.cloud.ts, live, layout-sweep, layout-sweep-states, layout-sweep-sites, local-first-library, engine-truth, guest, display, business, admin-flags, bf-accessibility, sign-in, storage, bf-overhaul-captures and sweepMembers.ts.
