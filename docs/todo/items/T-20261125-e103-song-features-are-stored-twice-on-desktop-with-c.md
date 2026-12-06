---
id: T-20261125-e103
title: Song features are stored twice on Desktop with core.engine_store on
area: storage
status: done
priority: normal
who: claude
created: 2026-11-25
source: One brain Phase 3, song read slice (PR #154)
commit: bce232d6
---

With the flag on, analysis writes features/{song_id}.npz as before and also publishes the same file to artifacts/ under its content key (engine_store.songs.features_key). The old file is kept so the flag can go off and so songs analysed before stay readable. cache_care does not sweep artifacts/ for songs that were removed. Good: once the flag is the default, stop writing the old file, move or drop the old files in one backed-up step, and teach cache_care the content keys.

2026-12-06: cache_care now sweeps the features kept by content under artifacts/ that no analysed song asks for (song removed, file changed, older analysis version), once every analysed song's hash or audio id is known and the folder is over an hour old. tests/test_cache_care.py (two new tests) passed with the store off and under SELECTA_TEST_ENGINE_STORE=1. Writing the old file only stops once core.engine_store is the default, so that part (and moving the old files in one backed-up step) is filed as T-20261206-00b0.
