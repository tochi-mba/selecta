---
id: T-20261125-b9c3
title: Hosted songs status should carry each song's title and artist from its tags
area: storage
status: done
priority: normal
who: claude
created: 2026-11-25
source: hosted player rework, walkthrough section 8, 2026-11-25
commit: 0274894c
---

GET /api/hosted/songs sends only the upload's file name, so the hosted card reads title and artist from it (displayNames). A song whose name is not 'Artist - Title' shows its file name. Good: the server reads the tags at probe time and sends title and artist; the card already uses them when present (hostedWords.songNames).

2026-12-06: GET /api/hosted/songs now carries title and artist per upload: what the catalogue calls the file's song (its own hash first, then another known hash; catalogue_link.names_of), artist null while unknown, both null when the catalogue has no live song for the file; the card already uses them (hostedWords.songNames). The duplicate rule still reads file names: filed as T-20261206-5e64. tests/test_name_from_tags.py::test_the_hosted_card_hears_what_the_catalogue_calls_each_song passed; test_hosted_gaps.py and test_hosted_stuck_jobs.py pass.
