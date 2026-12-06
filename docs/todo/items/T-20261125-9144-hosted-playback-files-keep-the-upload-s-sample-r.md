---
id: T-20261125-9144
title: Hosted playback files keep the upload's sample rate, so a 48 kHz song is resampled by the browser and by the export differently
area: storage
status: done
priority: normal
who: claude
created: 2026-11-25
source: hosted export work, walkthrough section 9
commit: 501330e7
---

play.proxy makes its FLAC at the asset's own sample rate (proxies.prepare passes asset.sample_rate), while seams and cue points are at the engine's 44.1 kHz. The browser resamples such a part with its own resampler and the export (workers/export_join.py) with soxr, so those parts are the same music but not the same samples, and the export of that part is not sample-exact. Good: playback files at 44.1 kHz always (a PROXY_VERSION bump), so the player and export read the same samples.

2026-12-06: Both the mix's ask (work/proxies.prepare) and the playback route (routes/cloud_proxy.py) ask play.proxy for 44.1 kHz (proxies.PLAYBACK_RATE), and the pairs answer says so. No PROXY_VERSION bump: the rate is one of the file's hashed inputs, so files already at 44.1 kHz keep their keys and are not made again, and a 48 kHz file is never asked for again. The hosted mix recording was re-recorded for the changed proxy jobs only. test_cloud_playback_proxy_lazy.py, test_hosted_pairs.py, test_cloud_over_quota.py, test_cloud_runner_audio.py 36 passed; seams route, gateway contract and provenance 73 passed.
