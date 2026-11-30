---
id: T-20261130-ccb4
title: Harmonic matches says a song the cloud studio failed on is still being measured
area: library
status: open
priority: normal
who: claude
created: 2026-11-30
source: feat/harmonic, Cloud harmonic matches
commit:
---

harmonic.progress counts a cloud library song with no facts as still being measured. A song the cloud studio failed to measure (a failed or quarantined analysis job) stays counted there for ever, so the page keeps saying it is being measured. Good: count failed ones apart (hosted_status.customer_status) and say how many could not be measured, linking to the uploads place's Try again.
