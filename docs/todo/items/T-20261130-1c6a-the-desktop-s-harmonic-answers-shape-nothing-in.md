---
id: T-20261130-1c6a
title: The Desktop's harmonic answers shape nothing in its mixes
area: local-app
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/harmonic-engine (cloud.harmonic_answers_shape_mixes)
commit: 31e30fea
---

On the Desktop, Discover's harmonic Yes and No are kept on the link (seam_book.status, routes/discover.py review_discovery) and nothing in the planner reads them: plan_set, the seam chooser and suggestions ignore them, and Links.tsx says so ('It never adds anything to a mix'). Cloud now follows them through SeamMemory.learn_chord_answers (src/selecta/cloud_brain/chord_answers.py, planner_core/chord_answers.py). Good looks like: the Desktop's mix build (routes/mixes.play_vibe), the seam request's chooser and /api/mix/suggest teach the same SeamMemory from engine_store.discovery.answered (or the seam_book table on the old path), behind a Desktop flag of its own, with Links.tsx and the Discover glossary saying what an answer does. The key-moved blend (cloud.key_moved_blend, planner_core/recipes/key_move.py) comes with it at little extra cost: the Desktop's own Python renderer already makes a key-moved part (render.script.KeyMove, render/engine.py), so once the chooser is handed the shared bars (enumerate_candidates(chords=...)) a pair that only lines up once moved gets it too; the Desktop flag would need to answer for chord_answers.key_moves_on, which today reads only the Cloud flag. The Desktop's seam path picks moves by name (seam_making.py, SeamRequest), so the key move has to ride in the seam's settings there, or the request has to carry the candidate.

2026-11-30: A Yes or No in the Desktop library now shapes its mixes behind discover.harmonic_answers_shape_mixes: engine_store.discovery.local_chord_answers (read-only, flag-gated) feeds SeamStore.remembered, which routes/mixes and /api/mix/suggest plan with; tests/test_harmonic_answers_local.py proves a Yes puts the two songs together in plan_set with the confirmed reason, and nothing is read with the flag off. Links.tsx, its Yes button and the glossary say what an answer does. The seam chooser's shared-bars and key-moved blend on the Desktop is T-20261130-e533.
