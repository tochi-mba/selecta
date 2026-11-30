---
id: T-20261130-e533
title: The Desktop's transition chooser does not play the blend on chords a member said yes to
area: local-app
status: open
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Harmonic lane (follow-up to T-20261130-1c6a)
commit:
---

With discover.harmonic_answers_shape_mixes on, a Yes on this computer now pulls the two songs together when a mix is ordered and a No takes their keys' credit away (local_chord_answers into SeamStore.remembered, tests/test_harmonic_answers_local.py). The seam itself is still chosen without the shared bars: SeamStore's chooser calls choose_transition without chords (seams.py, the cut_on_one fallback) and the Desktop's seam path picks moves by name (seam_making.py, SeamRequest), so the blend that lays one song's shared bars over the other's (chord_answers.lined_cues, LINED_UP_BONUS) and the key-moved blend (recipes.key_move; chord_answers.key_moves_on reads only cloud.key_moved_blend) are never offered on the Desktop. Good: the seam request carries memory.chords_line_up(a, b) to enumerate_candidates(chords=...), behind a Desktop flag for the key move that key_moves_on also answers to. seams.py is at 991 lines, so split it first.
