---
id: T-20261204-2264
title: Export leniency after the version-bump rule needs the owner's call
area: billing
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Exports made before ask was stored match by songs only, so one re-export with changed moves is free; the same ask after a correction is free. Good: the owner decides and the rule matches.

**Decided by the owner (2026-12-04, "do whatever is best"):** changed moves cost an export; that already holds for every export that stores its ask. Exports made before the ask was stored may re-export once free (a one-time transitional gap). A re-render caused only by an engine version change stays free.
