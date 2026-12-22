---
id: hosted-mix-and-export-by-ear
title: Listen to the hosted mix and its export on staging, on a computer and a phone
status: untested
priority: 1
area: storage
gear: [laptop-only, headphones, phone, staging-account]
session: cloud-staging
todos: [T-20261125-5ea2]
added: 2026-12-22
last_tested: ""
---

## Setup

- Staging, signed in as the hosted test account. Workers must be started first (the console's Workers page).
- The same songs in the local desktop app, to compare.
- Follow `docs/listening-procedure.md` for levels.

## Steps to try

1. Open Make a Mix and press Play; listen end to end.
2. Download the mix and listen to the file end to end.
3. Repeat the listen on a phone.
4. Play the same songs as a mix in the local app.

## What good looks like

- Every transition lands on the beat, the level does not jump at a join, and there are no clicks.
- The exported file sounds the same as the hosted playback and close to the local app's mix.

## Edge cases to poke

- Jump into the middle of a transition and play from there.
- A very quiet song next to a very loud one.
- Download on the phone over mobile data.
