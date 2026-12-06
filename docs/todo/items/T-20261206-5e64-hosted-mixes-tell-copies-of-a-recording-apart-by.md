---
id: T-20261206-5e64
title: Hosted mixes tell copies of a recording apart by the catalogue's names, not file names
area: storage
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

hosted_render.recording_of (one copy of a song per mix, same_recording_as) still reads title and artist from each upload's file name (title_artist), so two files with the same name within 3 s are one recording even when their tags differ, and two files of one recording under different names are planned twice. GET /api/hosted/songs now carries what the catalogue calls each file's song (catalogue_link.names_of, T-20261125-b9c3), and older uploads are named from their tags (storage.name_from_tags, T-20261129-9f92). Good: recording_of and plan_mix's planner names use the catalogue's title and artist where the catalogue has them (artist known), and the file name otherwise; test_hosted_mix_rules gains a case where the tags tell two same-named files apart. This changes which uploads a mix plans, so it needs its own flag.
