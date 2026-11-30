---
id: T-20261130-6ee8
title: Sweep Cloud harmonic matches in the background, not only while the page is open
area: library
status: done
priority: high
who: claude
created: 2026-11-30
source: feat/harmonic, Cloud harmonic matches
commit:
---

Cloud's harmonic sweep (engine_store.harmonic.catch_up) only runs while Make a Mix > Harmonic matches is open: about 2.5 minutes of server time for 750 songs and about 40 for 3,000, a couple of seconds a call. Good: a background task in selecta maintain (maintain_hosted.py) sweeps each workspace whose songs changed, a bounded slice per tick, so matches are ready when the member opens the page. Needs a decision on CPU share for the API or maintenance process.

2026-11-30: cloud.harmonic_background: facts saves mark the account; the maintenance leader's harmonic_sweep task sweeps marked accounts in a bounded run of its own (engine_store/harmonic_background.py); the page only reads progress
