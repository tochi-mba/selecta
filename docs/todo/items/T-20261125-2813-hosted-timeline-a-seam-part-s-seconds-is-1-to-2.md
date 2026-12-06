---
id: T-20261125-2813
title: Hosted timeline: a seam part's seconds is 1 to 2 samples longer than its clip file
area: storage
status: done
priority: normal
who: claude
created: 2026-11-25
source: hosted player rework, walkthrough section 8, 2026-11-25
commit: 330c78a9
---

hosted_render._timeline rounds the clip length (cues[2]) to 4 decimals; on 4 of 10 seams in the 12-song mix it is 1 to 2 samples longer than the rendered clip. The player plays the clip's real samples, so nothing is heard, but the timeline's total and every later part's start drift by those samples. Good: the length in whole samples from the clip itself.

2026-12-06: The seam workers (engine_handlers seam.render and the studio's render) now record each clip's own length in samples (cues.frames) beside the 4-decimal seconds, and the hosted timeline lays a clip's part from it (hosted_timeline.clip_seconds: frames / SAMPLE_RATE, so round(seconds * rate) is the clip's exact samples); a clip made before keeps its 4 decimals (up to 2 samples long, never heard: the player and export stop at the file's last sample). Export identity is unchanged (its hash rounds to 4 decimals). tests/test_hosted_clip_length.py 9 passed; the seam handler test checks frames equals the written clip; test_cloud_fixes, test_hosted_pairs (golden mix state) and test_hosted_export_join pass.
