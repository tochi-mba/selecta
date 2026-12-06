---
id: T-20261206-53ce
title: Edge shard 3 on the to-do branch fails 21 tests in 12 files that are not on main's list
area: ci
status: doing
priority: now
who: claude
created: 2026-12-06
source: to-do clear, lead, 2026-12-06
commit:
---

PR #238's run 47620204390 at 173afc5c: Edge E2E shard 3 was cancelled at the 60-minute job limit inside s3-0074-journey, after 21 tests failed on both tries (one more was flaky), so Playwright never printed their errors. Failing: mp-0289-stem-studio (03 and 06, about 1.2 minutes a try), mp-0294-export-and-study (02/03/04), mp-0295-overlays-and-toasts (07), mp-0296-motion (05), overlay-arbitration (the software keyboard), pages.e2e.ts:130 (nothing pressable half hidden behind the player on a phone), paired-theme (1920x1080 and 320x200; 375x667 flaky), polish-p0022-state-themes (55 and 131, light and dark), polish-p0032-p0036-skeleton-geometry (58 and 133), polish-p0033-library-skeleton-modes (comfortable, compact and cards), s3-0051-gallery-matrix (light and dark) and s3-0074-journey (cut off). None is on main's 4 Dec list (T-20261206-7749), so this branch's UI changes are the first suspects: the Action idle label and CopyButton (4d6e, ceb9), the density fade (7004), menus and tooltips at 320 px (b1a1, bd41, d19a), the one-line cutover note (cec5), the gallery's single Primary (eede) and the card estimates (b21e0a0f). The server's 'RuntimeError: No response returned' lines appear in every shard of every run and are not the cause. Good: each spec run alone locally (one worker, its own port and dist folder), its error read, and the page or the spec fixed, until shard 3 finishes green inside its time limit.
