---
id: T-20261125-3907
title: Decide whether the paid product may serve Cover Art Archive images
area: legal
status: open
priority: high
who: owner
created: 2026-11-25
source: Feel analysis, 2026-11-25 (ADR-0477, ADR-0478)
commit:
---

ADR-0478 fetches missing covers from the Cover Art Archive and stores them. Its own page grants no licence: Use the images at your own risk; covers belong to their owners. What to decide, ideally with counsel: serve them in the paid product (with the admin hide tool as the takedown path), or keep web covers off and show only art from the person's own files. The flag library.art_lookup stays off for customers until decided.

2026-12-06: Triage 2026-12-06: library.art_lookup is already on by default (e858e3cd, 2026-12-01) and its text in src/selecta/flags/library.json:111 says the owner cleared the sources' terms. No clearance record is filed in docs. Owner: confirm that is your decision; then this closes.
