---
id: T-20261125-8cd3
title: A mix planned in the account may name seam clips that only another device holds
area: devices
status: done
priority: high
who: claude
created: 2026-11-25
source: One brain edge-case pass, 2026-11-25 (ADR-0479)
commit: 18bfb04d
---

Device studio clips never leave the device that rendered them. A member who starts a mix on a laptop and opens it on a phone has the plan but not the clips, and maybe not the songs. Good: readiness is asked per device, the second device renders its own clips or says plainly which songs it does not have, and nothing shows as ready there by mistake.

2026-12-06: Already done by 18bfb04d (cloud brain seams): readiness is per device. GET /api/seams answers playable_here only for the device that attested a clip, the second device renders its own (one record, two attestations), the inspector shows a seam as made only from this device's own studio book (seamInspection.ts withInspection, deviceStudio madeFor), and Listen's QueueSources says which songs this browser has not been given. Checked 2026-12-06: tests/test_cloud_brain_seams.py::test_a_reported_seam_is_kept_seen_rated_and_learned_from passes.
