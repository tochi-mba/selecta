---
id: T-20261130-1c6a
title: The Desktop's harmonic answers shape nothing in its mixes
area: local-app
status: open
priority: normal
who: claude
created: 2026-11-30
source: feat/harmonic-engine (cloud.harmonic_answers_shape_mixes)
commit:
---

On the Desktop, Discover's harmonic Yes and No are kept on the link (seam_book.status, routes/discover.py review_discovery) and nothing in the planner reads them: plan_set, the seam chooser and suggestions ignore them, and Links.tsx says so ('It never adds anything to a mix'). Cloud now follows them through SeamMemory.learn_chord_answers (src/selecta/cloud_brain/chord_answers.py, planner_core/chord_answers.py). Good looks like: the Desktop's mix build (routes/mixes.play_vibe), the seam request's chooser and /api/mix/suggest teach the same SeamMemory from engine_store.discovery.answered (or the seam_book table on the old path), behind a Desktop flag of its own, with Links.tsx and the Discover glossary saying what an answer does. The key-moved blend (cloud.key_moved_blend, planner_core/recipes/key_move.py) comes with it at little extra cost: the Desktop's own Python renderer already makes a key-moved part (render.script.KeyMove, render/engine.py), so once the chooser is handed the shared bars (enumerate_candidates(chords=...)) a pair that only lines up once moved gets it too; the Desktop flag would need to answer for chord_answers.key_moves_on, which today reads only the Cloud flag. The Desktop's seam path picks moves by name (seam_making.py, SeamRequest), so the key move has to ride in the seam's settings there, or the request has to carry the candidate.
