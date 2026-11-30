---
id: T-20261130-b4c0
title: Keep a running room's opening features when the plan changes mid-room
area: rooms
status: open
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit:
---

A running room keeps its guest cap and length, but its Pro-only features (TV stage, rounds, Vibe Pulse, dedications) are plan flags decided per request, so a Pro host whose plan drops to Plus while a Party Room runs loses them mid-room. Keep the room flags the room opened with while it runs (first_free.extra_flags is the hook; the pass room already does this).
