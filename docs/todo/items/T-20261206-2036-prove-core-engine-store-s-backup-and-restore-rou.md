---
id: T-20261206-2036
title: Prove core.engine_store's backup and restore round trip on a copy of the real library, then turn it on
area: storage
status: open
priority: high
who: claude
created: 2026-12-06
source: flag review, lead, 2026-12-06
commit:
---

core.engine_store (core.json) is off only until its backup and restore round trip is proved on a copy of a real library. Good: copy ~/.selecta/selecta.sqlite (and the features and artifacts it names) into a temporary home, never the original; run the Desktop with the flag on through an upgrade backup, a restore and a read of ratings, seams and analysis; compare every table and file with the flag-off copy; write the numbers here; then default it on and do T-20261206-00b0.
