---
id: T-20261206-0398
title: Run local audio jobs through core.durable_local_jobs on a copy library and show the renders match, then turn it on
area: local-app
status: done
priority: high
who: claude
created: 2026-12-06
source: flag review, lead, 2026-12-06
commit: 8286ba24
---

core.durable_local_jobs (core.json) is built (ADR-0394 SC-0394-04: seam renders, analysis, exports and lyrics all have durable paths that call the same SeamStore.render_now and analyse_song) but off, waiting on the check that transitions sound the same. Good: on a temporary home with a copy of a few songs, render the same mix's seams with the flag off (stdin pipe) and on (durable jobs) and show the clips are byte for byte the same; kill the app mid-render and show the work resumes on restart; then default it on, with the evidence in its about.

Proof, 6 Dec 2026 (lane flagproof). A temporary home built from tests/e2e_server.py's made-up library plus one new made-up song, run as `selecta web` with `-render.spare_time` and the flag off, then on (a copy of the same start each time). Mix: songs 1, 10 and 12 (all 120 BPM, 8A).
- Seams: both seams' clip.flac and preview.flac had the same SHA-256 off and on (b6f3ca79...: clip 5ac6d183..., preview 614a888c...; c33e35ea...: clip 74fdadac..., preview 0856002f...), and the same seam records. Off took 82 s, on 131 s on a machine at full load from other lanes.
- Analysis: the new song's analysis row and arrays were the same off and on.
- Export: the whole-mix FLAC was the same file off and on (62c822fe...). With the flag on the job also leaves its resume receipt (.<name>.verified) beside it in the library home's exports folder, by design.
- Kill: with one seam rendering and one queued, the app and its two durable seam workers (4 processes) were killed. On restart both seams were ready within 61 s with no action (the half-made one on its second attempt), and the audio was byte for byte the same as with the flag off.
- One record differed after the kill: the first seam's `tried` list was empty instead of naming filter_sweep. On restart the second seam (a filter sweep) finished first, so the fallback order, which puts the moves the mix has used least first, tried bass_swap_blend first and never tried filter_sweep. The chosen move and the audio were the same. This depends on which seam finishes first, flag off or on; filed as its own to-do.
Defaulted on with this evidence in its about. tests/test_local_durable_jobs.py's flag-off test now turns the flag off itself; that file, test_local_durable_seams.py, test_nothing_lost_local.py and test_flow_export_jobs.py pass (test_flags.py's catalogue check waits on the lead's docs/flags.md regeneration).

2026-12-06: core.durable_local_jobs on by default: seams, analysis and export byte for byte the same off and on; killed mid-render, the work resumed by itself with the same audio. test_local_durable_jobs.py, test_local_durable_seams.py, test_nothing_lost_local.py and test_flow_export_jobs.py pass.
