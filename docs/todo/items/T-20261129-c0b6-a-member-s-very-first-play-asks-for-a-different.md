---
id: T-20261129-c0b6
title: A member's very first Play asks for a different mix than Shape first or Save draft
area: editor
status: open
priority: normal
who: owner
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green)
commit:
---

mixes.first_peak makes only the very first Play send first=true (the planner opens on its strongest hand-off). Shape first never sends it and the server ignores it for a draft, so ADR-0097's S4-0097-02 (the three card buttons ask for the same mix) no longer holds for that one build. web/src/views/s4CardActionParity.test.tsx now states the exception. Owner to decide: keep it (and amend S4-0097-02's wording), or have Shape first and Save draft ask the same on a first mix.
