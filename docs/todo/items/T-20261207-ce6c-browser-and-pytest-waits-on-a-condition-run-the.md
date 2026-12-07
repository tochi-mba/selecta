---
id: T-20261207-ce6c
title: Browser and pytest waits on a condition; run the unrun Playwright configs and slow tests nightly
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

172 waitForTimeout in 77 e2e files and 72 time.sleep in 37 pytest files wait a fixed time; the business, content, kiosk, labs and reconcile Playwright configs (about 11 specs) and the 4 @slow pytest tests run in no workflow. Good: waits on a condition, a count that may only fall, and the configs and slow tests in the nightly workflow (or deleted when they duplicate another).
