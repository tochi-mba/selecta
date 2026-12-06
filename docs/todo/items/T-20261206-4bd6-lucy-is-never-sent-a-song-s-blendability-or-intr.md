---
id: T-20261206-4bd6
title: Lucy is never sent a song's blendability or intro and outro runway
area: lucy
status: doing
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lead, 2026-12-06
commit:
---

b6ec6cb3 (2 Dec) gave cloud_ops._TRACK_FIELDS specs for blendable, intro_bars and outro_bars, but no field list (cloud_port.BASE_FIELDS, TAG_FIELDS, MEASURED_FIELDS) names them, so CloudData.track_fields() never offers them and Lucy never saw them; tests/test_lucy_cloud_cansee.py failed on main because of it. The to-do clear PR removed the three unreachable specs (a313d65b), so nothing Lucy sees changed. cloud_measured.py still computes the three facts and the transition ops still read them. Good looks like: decide whether Lucy should see them while she builds a mix. If yes, add them to MEASURED_FIELDS under lucy.cloud_measured, give each words in cloud_cansee.WORDS (the settings list of what the AI provider is sent), update the flag's about, and measure the extra tokens per turn on a large library first.
