---
id: T-20261130-ccb4
title: Harmonic matches says a song the cloud studio failed on is still being measured
area: library
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/harmonic, Cloud harmonic matches
commit: 2c710c47
---

harmonic.progress counts a cloud library song with no facts as still being measured. A song the cloud studio failed to measure (a failed or quarantined analysis job) stays counted there for ever, so the page keeps saying it is being measured. Good: count failed ones apart (hosted_status.customer_status) and say how many could not be measured, linking to the uploads place's Try again.

Checked 2026-11-30 (PR #210, Harmonic lane): still true. engine_store/harmonic.progress counts every song with no facts but a cloud copy (local_media.store.cloud_copies) as `measuring`, and never looks at the copy's analysis job. What the fix needs: for those copies, read each asset's sha256, its job with hosted_render._latest_jobs_map(conn, ws, ANALYSE, [analysis_hash(sha)]) and hosted_limits.too_long(duration); count a failed, quarantined or cancelled job (hosted_status.customer_status state "failed") as a new `failed` field instead of `measuring`; then harmonicWords.accountWords says how many could not be measured and BrowserHarmonicMatches links to the uploads place, which it does not receive today (CloudSongsAnalysis gets `upload: {path, label}` from the shell; CloudShell.tsx is at 855 lines and owned by another lane on PR #210, so the prop has to be threaded there first). Importing hosted_render into engine_store.harmonic must also pass tests/test_cloud_api_import_weight.py.

2026-12-06: harmonic.progress adds failed (job failed, quarantined or cancelled, no result made) and too_long, both out of measuring; harmonicWords says them and BrowserHarmonicMatches links to the uploads place (threaded in CloudShellPages). Tests: tests/test_cloud_harmonic_matches.py progress test, web/src/cloud/harmonicMatches.test.tsx.
