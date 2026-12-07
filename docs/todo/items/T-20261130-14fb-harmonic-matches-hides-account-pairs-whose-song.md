---
id: T-20261130-14fb
title: Harmonic matches hides account pairs whose song is only on another device
area: library
status: done
priority: later
who: claude
created: 2026-11-30
source: feat/harmonic, Cloud harmonic matches
commit: 707ecf69
---

The Cloud page lists an account chord match only when both songs play from this browser (this device or the cloud library). A pair with a song held only on another device is hidden, though the account found it. Good: list it with Hear turned off and the device that holds it named (ADR-0475 holdings), so it can still be answered.

2026-12-06: cloud.harmonic_elsewhere: discovery songs carry heldElsewhere from the ADR-0475 holdings; accountDiscoveries lists pairs whose songs are hearable or held elsewhere, with elsewhere naming the device; the card disables Hear and says where to hear it. Vitest web/src/cloud/harmonicElsewhere.test.tsx.
