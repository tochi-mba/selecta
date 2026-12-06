---
id: T-20261204-9716
title: Old device facts records (web-dsp-1) are never pruned
area: library
status: done
priority: later
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 8933a460
---

The derived store keeps both ports. Good: prune superseded records.

2026-12-06: Any replace deletes every other known facts version's arrays under the song's hash and audio ids; a song whose superseded arrays predate this is pruned the next time it is measured.
