---
id: T-20261206-0398
title: Run local audio jobs through core.durable_local_jobs on a copy library and show the renders match, then turn it on
area: local-app
status: open
priority: high
who: claude
created: 2026-12-06
source: flag review, lead, 2026-12-06
commit:
---

core.durable_local_jobs (core.json) is built (ADR-0394 SC-0394-04: seam renders, analysis, exports and lyrics all have durable paths that call the same SeamStore.render_now and analyse_song) but off, waiting on the check that transitions sound the same. Good: on a temporary home with a copy of a few songs, render the same mix's seams with the flag off (stdin pipe) and on (durable jobs) and show the clips are byte for byte the same; kill the app mid-render and show the work resumes on restart; then default it on, with the evidence in its about.
