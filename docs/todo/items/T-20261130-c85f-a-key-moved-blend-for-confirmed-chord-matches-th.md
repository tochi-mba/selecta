---
id: T-20261130-c85f
title: A key-moved blend for confirmed chord matches that only line up once moved
area: editor
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/harmonic-engine (cloud.harmonic_answers_shape_mixes)
commit: 5ed9b3c7
---

A Yes on Harmonic matches now pulls the two songs together in the account's mixes, and where their chords line up as recorded the transition chooser offers the blend on the shared bars (src/selecta/planner_core/chord_answers.py). Most matches only line up once one song is moved some semitones (the owner's example: FRE$H and WITH YOU, keys 2A and 1A, moved 5 semitones), and nothing in a SelectaDJ mix moves a song's pitch, so those pairs get the pull and an ordinary hand-over. Good looks like: a key-moved harmonic blend move that plays the incoming song moved by the link's semitones (pitch only, tempo kept) across the eight shared bars and eases it back to its own key after, in the Desktop render, the hosted worker and the browser engine alike, audited by the harmony check, behind its own flag; then lined_cues offers it for any confirmed pair, not only semitones 0. Mind the signed-out page's promise that a song's pitch never slides when its tempo is matched: this is a deliberate key move, so that copy needs a look too.

2026-11-30: Built behind cloud.key_moved_blend (branch feat/key-moved-blend): planner_core/recipes/key_move.py, render.script.KeyMove, chooser on the moved key with the same head start, hosted seams and cloud studio seams carry the move, device studio and live engine pass it over (device music: T-20261130-a894). The landing promise now reads 'Let a song's pitch slide with its tempo'.
