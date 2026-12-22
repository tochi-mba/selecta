---
id: loop-room-and-tempo-bridge-by-ear
title: Listen to the loop room and tempo bridge moves
status: untested
priority: 2
area: local-app
gear: [laptop-only, headphones]
session: desktop-listening
todos: [T-20261126-acdf]
added: 2026-12-22
last_tested: ""
---

## Setup

- The desktop app in the repo. Both moves are on by default, so this checks what ships.
- Run `uv run selecta move-trial loop_room --register` and `uv run selecta move-trial tempo_bridge --register`.

## Steps to try

1. Grade the pairs in the Workshop's Blind listening study.
2. Run `uv run selecta listening-report loop_room-trial` and the same for `tempo_bridge-trial`.
3. To hear one pair directly: `uv run selecta mix A B --style loop_room`.

## What good looks like

- Loop joins have no click or stutter on the bar line.
- The repeats feel like a held groove, the bridge's stripped bars like a breakdown.
- Each move's reel rates above what the planner picks without it.

## Edge cases to poke

- A song with a swung or drifting beat.
- A pair far apart in tempo, where the tempo walk may be audible.
- If a reel rates down, record it with `fail --make-todo`: the rankings in `planner_core/choose.py` are guesses until heard.
