---
id: T-20261130-e533
title: The Desktop's transition chooser does not play the blend on chords a member said yes to
area: local-app
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Harmonic lane (follow-up to T-20261130-1c6a)
commit: 863a0458
---

With discover.harmonic_answers_shape_mixes on, a Yes on this computer now pulls the two songs together when a mix is ordered and a No takes their keys' credit away (local_chord_answers into SeamStore.remembered, tests/test_harmonic_answers_local.py). The seam itself is still chosen without the shared bars: SeamStore's chooser calls choose_transition without chords (seams.py, the cut_on_one fallback) and the Desktop's seam path picks moves by name (seam_making.py, SeamRequest), so the blend that lays one song's shared bars over the other's (chord_answers.lined_cues, LINED_UP_BONUS) and the key-moved blend (recipes.key_move; chord_answers.key_moves_on reads only cloud.key_moved_blend) are never offered on the Desktop. Good: the seam request carries memory.chords_line_up(a, b) to enumerate_candidates(chords=...), behind a Desktop flag for the key move that key_moves_on also answers to. seams.py is at 991 lines, so split it first.

2026-12-06: Done. seams.py split first (SeamStore's history half is seam_recall.SeamRecall; seams.py 853 lines). The Desktop seam request hands memory.chords_line_up(a, b) to enumerate_candidates(chords=...) in seam_making._bar_cue_tries, and the cut_on_one fallback in _best_move gets them too, so the blend on the shared bars is offered and put ahead with the confirmed reason. A pair that only lines up once moved gets the key-moved blend (seam_making._played_as) behind the new discover.key_moved_blend; chord_answers.key_moves_on answers to it where no account's answers are bound and to cloud.key_moved_blend where they are. The flag is on with test evidence (tests/test_harmonic_answers_local.py: the Desktop's seam is the chooser's own key-moved blend, B moved over the shared bars alone, back in key before the clip ends, A untouched; off: an ordinary hand-over). docs/flags.md needs regenerating at the merge point (test_flags catalog test).
