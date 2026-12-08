---
id: T-20261207-9f67
title: Turn the remaining fixed browser and pytest waits into waits on a condition
area: ci
status: open
priority: later
who: claude
created: 2026-12-07
source: smell audit second pass, lane C3, 2026-12-07
commit:
---

tests/test_fixed_waits.py caps waitForTimeout at 167 (web/e2e, e2e-cloud, e2e-business) and time.sleep at 59 (tests/). Read one by one, most are on purpose: absence checks (nothing happens for six seconds), measured frame rates, lease expiry, a server restart window, or a sleep inside an existing poll loop. The rest are 'let it settle' waits after a navigation or viewport change (finishing.e2e.ts, mp-* specs) that could wait on document.fonts.ready and finished animations, or on the element the next step reads. Good: each settle wait replaced by its condition, each run alone in Edge, and the ceilings lowered to match.
