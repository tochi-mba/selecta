---
id: T-20261125-9e2e
title: Choose the hosted key detector (S-KEY is blocked; chroma differs)
area: legal
status: done
priority: high
who: owner
created: 2026-11-25
source: docs/engineering/cloud-library-walkthrough.md
commit: a6763513
---

Hosted analysis uses the chroma key fallback because S-KEY is non-commercial only (doc 10 s10.3). The walkthrough measures how often the two disagree on these songs. Choose: train or license a key model, or accept chroma.

2026-12-01: Decided 2026-12-01 under the owner's delegation ('do what u think is best'): Cloud keeps the chroma key, which is commercially clean. S-KEY stays blocked (non-commercial weights) and so do the other known key models: madmom's are non-commercial, Essentia is AGPL, libKeyFinder is GPL. The planner already leans on key softly (FAR_KEYS gate, measured overlap roughness with planner.true_key). Follow-up: give the chroma key a per-song confidence (T-20261201 item filed with this note).
