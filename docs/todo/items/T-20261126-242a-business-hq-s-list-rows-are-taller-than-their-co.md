---
id: T-20261126-242a
title: Business HQ's list rows are taller than their content
area: rooms
status: done
priority: later
who: claude
created: 2026-11-26
source: polish pass report, PR #170 (layout sweep)
commit: c83273c4
---

Business HQ's virtual list estimates each row's height too tall, so rows stay taller than their content at every width. Good: the estimate matches the drawn row, or the list measures rows, so there is no extra space between them.

2026-12-06: 2026-12-06, lane ui: the grid now measures. Before paint it reads the drawn rows at their own height and uses the tallest as the one pitch for this width and wall; a taller row scrolling in grows it, keeping the rows on screen in place; a new width or the wall starts it again from the last pitch, so nothing jumps to the guess. ROW_HEIGHT 152 and WALL_ROW_HEIGHT 200 are only the guess before the first measure (and jsdom's). Business harness ?grid=40 in headless Edge: rows 152px became 72px at 1280, 90px at 700 and 144px at 400, the tallest row's own height. VenueHealthGrid.test.tsx checks rows and tops follow the tallest drawn row.
