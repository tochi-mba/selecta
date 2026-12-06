---
id: T-20261124-b3c7
title: Share stems between accounts on one browser by fingerprint
area: library
status: done
priority: later
who: claude
created: 2026-11-24
source: ADR-0469 amendment 1
commit: f602c281
---

Stem windows already have content keys under cloud.content_cache, but the player plans them without a content hash, so they stay per workspace. Pass a proven hash into the stem prefetcher, and never write a shared stem from a hosted copy this device has not hashed.

2026-12-06: cloud.shared_stems: the resolver says whether a held hash is proven; the player's prefetcher reads stems under it then its own key, and writes under it only when getAudio proves the bytes were that file on this device. Hosted copies and other versions stay per workspace. Vitest web/src/dsp/stems/sharedStems.test.ts.
