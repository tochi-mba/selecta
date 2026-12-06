---
id: T-20261204-1543
title: Dev tools read the exit bar from overlap[0], which vocals out moved
area: library
status: doing
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

reel and cli read overlap[0]; for acapella_out it is now where the voice-alone stretch starts. Good: they read the cut.
