---
id: T-20261124-2629
title: Housekeeping once per device across tabs: presence, holdings reports, scans (ADR-0475 F42 to F44)
area: devices
status: done
priority: high
who: claude
created: 2026-11-24
source: ADR-0475 checklist, coordinator brief 2026-11-25
commit: f3164895
---

Open item from the ADR-0475 edge-case table; see the ADR's R1 to R12 and sections A to I for what good looks like.

2026-11-25: F42 in part (duplicate holdings reports across tabs skipped); F43 and F44 open

2026-12-06: F42 was in part (holdings reports); presence is per device. F43 was already done by the import follow (importSession.ts followImportElsewhere: one tab imports, others show its progress). F44 fixed here: useShellPreviews.ts joins the Cloud shell to audio/focus.ts, so a preview in any tab pauses the mix and a mix start stops previews elsewhere. ADR-0475 updated. useShellPreviews.test.ts and focusEdges.test.tsx pass.
