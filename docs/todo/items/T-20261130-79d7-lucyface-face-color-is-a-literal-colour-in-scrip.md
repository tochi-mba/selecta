---
id: T-20261130-79d7
title: LucyFace FACE_COLOR is a literal colour in script
area: lucy
status: open
priority: later
who: claude
created: 2026-11-30
source: PR #210 Phase 7 Landing lane, s4-colour-consumers.test.ts
commit:
---

web/src/styles/s4-colour-consumers.test.ts fails on lucy/face/moods.ts: export const FACE_COLOR = '#10150f' (from 3114e10c). Read --lucy-face-ink from tokens.css at run time for the avatar's color attribute, or list it with a reason in the test's allowed map. Done when the test passes.
