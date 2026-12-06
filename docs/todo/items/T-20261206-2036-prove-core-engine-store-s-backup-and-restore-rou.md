---
id: T-20261206-2036
title: Prove core.engine_store's backup and restore round trip on a copy of the real library, then turn it on
area: storage
status: done
priority: high
who: claude
created: 2026-12-06
source: flag review, lead, 2026-12-06
commit: 72004f5a
---

core.engine_store (core.json) is off only until its backup and restore round trip is proved on a copy of a real library. Good: copy ~/.selecta/selecta.sqlite (and the features and artifacts it names) into a temporary home, never the original; run the Desktop with the flag on through an upgrade backup, a restore and a read of ratings, seams and analysis; compare every table and file with the flag-off copy; write the numbers here; then default it on and do T-20261206-00b0.

2026-12-06 proof (lane flagproof). The owner's selecta.sqlite (2,289,664 bytes, sha256 d8ab2f79...0749, no WAL beside it), features/ (90 files) and seam-history/ (178 files) were byte-copied once into a scratch home; nothing under ~/.selecta was opened by SQLite. In the copy every song's path was pointed at a folder that does not exist, the same in every copy, so no step could read or stat the music. Each start was its own process with SELECTA_FLAGS set, through api.create_app and the start's seam import (run in line). Library: 2,499 songs, 90 analysed, 90 lyrics rows, local schema 3, no ratings rows, no mixes.
- Flag off, two starts: the reference. The only change a start makes is Lucy's 10 inferred facts (lucy_memory 0 to 10), which both paths write on read.
- Flag on, first start: one upgrade backup (selecta-schema3-...sqlite), identical to the copy in every table (tools/library_compare.py: no table different, none new); engine stamp at head (lib0013audiowas); all 25 shared tables' rows the same as the flag-off file over its columns; 11 new tables, with 178 seams, 178 seam_history and 124 seam_verdicts rows from the seam import (178 files, 0 unreadable). Second start: no second upgrade backup, the import changed nothing (178 unchanged).
- Reads, each start, compared with the flag-off answers: 279 pages, all 200 (library, songs, mix, drafts, draft names, requests, discoveries, memory, memory/ratings, Lucy conversations and memory, the 90 analysed songs one by one, and all 178 seams by key), plus load_song for all 90 analysed songs (every array hashed) and the rated-seam read. All equal. (Lucy's inferred facts are compared in a fixed order: they tie on updated_at and come back in a different order between two flag-off starts too.)
- Backup with the flag on: 761,295 bytes, 179 files (the database and 178 seam records). A rating added after it was seen, then the restore was staged and the next start applied it: status no problem, not pending, rollback kept; the file equal to the one at backup in every table, nothing new; still one upgrade backup; all reads equal to the flag-off ones.
- The same backup staged into another copy and started with the flag OFF: applied without a problem; every table equal to the flag-off file; all reads equal.
- Files: features/ and seam-history/ in all three homes byte-identical to the copy; no artifacts written.
- Start times (create_app plus the seam import): off 0.8 s, on first start 1.9 s, later 1.2 s, after the restore 1.9 s.
Result: PASS. Defaulted on in core.json with the numbers in its about. The store tests that used flags.use("") for the flag off now name -core.engine_store.

2026-12-06: Proved on a byte copy of the owner's library (numbers above): PASS. core.engine_store defaults on with the evidence in its about. Store tests now name -core.engine_store for the flag off; tests/test_engine_store_*.py, test_local_upgrade, test_local_backup, test_upgrade, test_audio_identity_desktop and test_flags_bound passed (153 tests); test_flags catalogue check waits on the lead's docs/flags.md regeneration.
