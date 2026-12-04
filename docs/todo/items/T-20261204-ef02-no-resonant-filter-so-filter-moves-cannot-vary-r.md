---
id: T-20261204-ef02
title: No resonant filter, so filter moves cannot vary resonance
area: library
status: open
priority: later
who: claude
created: 2026-12-04
source: PR #234 (move variations), docs/research/move-variations.md
commit:
---

DJ filter sweeps often ride a resonance peak at the cutoff; neither render engine has a resonant filter (render/dsp.py sweep filters and web/src/dsp/render/filters.ts are zero-phase without a peak), so filter sweep, filter drop and loop roll variations cannot vary resonance. Good: a resonant filter in both engines at parity, behind a flag, with a resonance dimension added to those moves' variations.
