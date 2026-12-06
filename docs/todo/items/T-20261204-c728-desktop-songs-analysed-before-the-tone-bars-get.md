---
id: T-20261204-c728
title: Desktop songs analysed before the tone bars get no tone match
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 8150f019
---

No automatic tone backfill on the Desktop. Good: backfill or re-analyse on demand.

2026-12-06: Desktop songs analysed before the tone bars or the drum pattern are measured again in spare time (analysis/refresh.py, flag analysis.refresh_bar_features, on): once no song waits for its first analysis, never while paused, after any mix that is rendering, lowest priority, no models loaded; beats and key kept, so no bar moves and every seam stays; a failure leaves the older analysis standing. selecta analyse --refresh does the same on demand. Cloud already refreshes in place (hosted_refresh.py, FEATURES_REVISION 2). Tests: tests/test_features_refresh.py.
