---
id: T-20261206-65b7
title: Calibrate kick lag and switch step against ratings once about 40 rated seams carry them
area: editor
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane engines, 2026-12-06
commit:
---

Both audits now keep 'kick lag ms' and 'switch step lu' on every seam record: the Desktop since PR #221, the device studio since T-20261201-4fff (auditMeasures.ts, sent with the seam report and kept by seams_routes.record_of_report). On 2026-12-06 none of the 178 rated seams in seam-history carried either, so there was nothing to calibrate. Good: once about 40 newly rated seams carry them (count with selecta ratings, or grep seam-history and the account's records), test whether a lag over 10 ms or a step over 1 LU separates Good from Bad; make either a gate only if it does, behind a flag, in both audits.
