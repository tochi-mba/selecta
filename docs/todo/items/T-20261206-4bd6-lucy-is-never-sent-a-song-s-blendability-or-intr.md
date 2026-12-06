---
id: T-20261206-4bd6
title: Lucy is never sent a song's blendability or intro and outro runway
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lead, 2026-12-06
commit: 671e10e0
---

b6ec6cb3 (2 Dec) gave cloud_ops._TRACK_FIELDS specs for blendable, intro_bars and outro_bars, but no field list (cloud_port.BASE_FIELDS, TAG_FIELDS, MEASURED_FIELDS) names them, so CloudData.track_fields() never offers them and Lucy never saw them; tests/test_lucy_cloud_cansee.py failed on main because of it. The to-do clear PR removed the three unreachable specs (a313d65b), so nothing Lucy sees changed. cloud_measured.py still computes the three facts and the transition ops still read them. Good looks like: decide whether Lucy should see them while she builds a mix. If yes, add them to MEASURED_FIELDS under lucy.cloud_measured, give each words in cloud_cansee.WORDS (the settings list of what the AI provider is sent), update the flag's about, and measure the extra tokens per turn on a large library first.

2026-12-06: lane lucy: blendable, intro_bars and outro_bars join MEASURED_FIELDS under lucy.cloud_measured, with cansee words and the flag's about updated; a 0-bar runway is not sent. Measured on a copy of a real library (2,493 songs, 90 analysed): largest turn tool +79 to 13,292 (budget 13,500), prompt paragraph +121 characters, a tracks.details all-fields row +76. tests/test_lucy_cloud_cansee.py (new test, on PostgreSQL) and test_lucy_cloud_facts_ops.py pass. docs/flags.md is left for the lead to regenerate.
