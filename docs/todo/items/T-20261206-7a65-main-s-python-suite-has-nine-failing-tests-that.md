---
id: T-20261206-7a65
title: Main's Python suite has nine failing tests that no run has reported
area: ci
status: open
priority: now
who: claude
created: 2026-12-06
source: to-do clear, lead, 2026-12-06
commit:
---

Found on PR #238's run 47620204390 (Python shards 2 and 3) and confirmed by running each test against main's own code (a187c1ec), where all fail the same way. (1) test_lucy_cloud_facts_ops.py::test_the_two_operations_stay_small_in_the_loose_dialect: the one tool is 17,543 characters in the loose dialect against an 11,000 budget. (2, 3) test_lucy_cloud_usage_other_limits.py::test_a_message_that_reaches_the_per_turn_cap_says_so_with_its_own_note, both paths: the reply so far is lost and the message is only the stop note. (4) test_lucy_cloud_actions_units.py::test_a_kept_seed_resolves_to_the_approved_input_exactly: next: waiting for approval. (5) test_mix.py::test_journey_candidates_are_split_by_musical_family: slow_burn is still offered unsplit. (6) test_r8d_backend_speed.py::test_load_song_never_reads_the_waveform_or_raw_beats: load_song's columns changed. (7) test_local_media_versions.py::test_nothing_new_reads_local_songs_without_going_through_listed_songs: engine_store/chord_index_schema.py and others read local_songs directly. (8) test_bf_revocation_drill.py::test_grant_use_revoke_drill: the granted upload stays checking. (9) test_launch_operator_checklist.py::test_every_setting_the_code_reads_is_in_the_checklist: SELECTA_BUILD, SELECTA_DB_MAX_OVERFLOW, SELECTA_DB_POOL_RECYCLE, SELECTA_DB_POOL_SIZE, SELECTA_HEALTH_RESTARTS_PER_HOUR and more are missing from Section 11. The contrast table (test_s4_contrast_pairs) was stale on main too and is rewritten on feat/todo-clear (d9b7e235). Python shards 2 and 3 also spent 59 minutes in tests and were cancelled at the 60-minute job limit (shard balance is T-20261201-4d35). Good: each decided (code wrong, or test out of date naming the commit that changed the behaviour) and fixed, until the three Python shards are green inside their time limit.
