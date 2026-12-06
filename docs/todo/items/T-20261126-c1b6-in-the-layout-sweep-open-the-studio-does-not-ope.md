---
id: T-20261126-c1b6
title: In the layout sweep, Open the Studio does not open the Studio
area: editor
status: done
priority: normal
who: claude
created: 2026-11-26
source: polish pass report, PR #170 (layout sweep)
commit: a93a3bd0
---

In the desktop layout sweep (web/e2e/layout-sweep-states.e2e.ts), clicking "Open the Studio" did not open the Studio, so only the Seam Inspector's Studio tab was measured for sideways scroll. Find out whether the button is broken for members or the sweep clicks it before it is ready. Good: the sweep opens the full Studio at every width and it keeps to the window.

2026-12-06: 2026-12-06, lane ui: the button works for members. It is drawn only after the inspector's GET /mix/1/options answers, and the sweep pressed before that, so the press found nothing and the catch swallowed it (the wait for the options has been there since e65bc775). Measured in headless Edge: the Studio grid draws its 64 cells about 3.9 s after the press. The sweep now asserts the inspector, presses Open the Studio with a 15 s limit and waits for the grid, so a broken button fails the spec.
