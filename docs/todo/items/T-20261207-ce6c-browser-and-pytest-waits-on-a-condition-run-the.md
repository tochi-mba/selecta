---
id: T-20261207-ce6c
title: Browser and pytest waits on a condition; run the unrun Playwright configs and slow tests nightly
area: ci
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: c26eb3f5a
---

172 waitForTimeout in 77 e2e files and 72 time.sleep in 37 pytest files wait a fixed time; the business, content, kiosk, labs and reconcile Playwright configs (about 11 specs) and the 4 @slow pytest tests run in no workflow. Good: waits on a condition, a count that may only fall, and the configs and slow tests in the nightly workflow (or deleted when they duplicate another).

2026-12-07: nightly.yml runs the business, content, kiosk, labs and reconcile configs and pytest --slow -m slow on Sundays and by hand, and its report counts them; tests/test_fixed_waits.py caps waitForTimeout at 167 and time.sleep at 59 so both may only fall; the Library scroll in finishing.e2e.ts waits until the page stops growing. Most remaining waits are on purpose (absence checks, measured timing, lease expiry, poll loops); the settle waits are T-20261207-9f67. Passed: finishing.e2e.ts mini-player test alone in Edge, test_fixed_waits, test_workflows, test_ci_workflow_caches
