---
id: T-20261201-c5be
title: Lucy actions: sweep actions stuck at applying
area: lucy
status: doing
priority: later
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit:
---

Accept claims the row (status applying) before it runs the step. A process that dies between the claim and the end leaves it applying for ever, and the card shows Applying. Good: a sweep that marks an applying row older than a minute (and not a page-run kind) failed with plain words, so Try again works.
