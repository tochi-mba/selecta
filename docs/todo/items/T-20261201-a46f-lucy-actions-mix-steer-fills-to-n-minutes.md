---
id: T-20261201-a46f
title: Lucy actions: mix.steer fills to N minutes
area: lucy
status: done
priority: later
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit: e2d88588
---

mix.steer takes a direction and a number of songs (1 to 8), as proposals.liveSteer does. The design also names 'fills to N min'. Good: a minutes input that adds songs until their length reaches it, capped at the mix's 200 songs.

2026-12-06: lane lucy: mix.steer takes minutes (1 to 180) and adds steered songs until they fill that long, capped at 200 songs; the card says about N minutes. test_lucy_cloud_actions_units.py (new test) and the steer tests in test_lucy_cloud_actions.py pass; tool budget test passes at 13,366.
