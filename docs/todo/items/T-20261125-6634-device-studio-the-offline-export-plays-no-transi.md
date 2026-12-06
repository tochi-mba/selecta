---
id: T-20261125-6634
title: Device studio: the offline export plays no transitions
area: local-app
status: done
priority: high
who: claude
created: 2026-11-25
source: ADR-0479 and the owner's plan approval, 2026-11-25
commit: 072b1daf
---

web/src/engine/render.ts joins songs end to end with a 30 ms crossfade and plays no seam, no loudness gain, and the export panel was never built (localExport is null in web/src/cloud/CloudShell.tsx). Good looks like: an exported file sounds like what was played. ADR-0479 phase 5.

2026-12-06: Found settled in triage 2026-12-06: 072b1daf built the export panel and web/src/cloud/localExport.ts, which writes the transitions playback plays (see T-20261126-96d3). CloudShell.tsx:242 wires it.
