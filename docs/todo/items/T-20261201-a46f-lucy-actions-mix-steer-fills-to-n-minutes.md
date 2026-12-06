---
id: T-20261201-a46f
title: Lucy actions: mix.steer fills to N minutes
area: lucy
status: doing
priority: later
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit:
---

mix.steer takes a direction and a number of songs (1 to 8), as proposals.liveSteer does. The design also names 'fills to N min'. Good: a minutes input that adds songs until their length reaches it, capped at the mix's 200 songs.
