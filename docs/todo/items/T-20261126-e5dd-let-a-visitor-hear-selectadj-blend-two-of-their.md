---
id: T-20261126-e5dd
title: Let a visitor hear SelectaDJ blend two of their own songs before signing up
area: branding
status: done
priority: high
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 4f92eb11
---

The landing page (web/src/cloud/Welcome.tsx) has a drawn blend, three benefits and three steps, but no sound, so nobody can hear what SelectaDJ does before making an account. The research (worth-paying-for.md, sections 2 and 4) says the first session is the sale, that letting people use a product before signing up lost no paying customers in ChartMogul's data, and that the audio pattern to copy is LANDR's free preview of your own track.

Good looks like: a 'Blend two of your songs' action on the landing page. The visitor picks two files, SelectaDJ analyses and blends them in the browser, nothing is uploaded, no account is needed, and the blend plays with a short line saying why it worked (key, tempo, phrase). Full sets, Lucy and Rooms then need an account. First check that the browser engine (web/src/engine, web/src/dsp) can analyse and render a seam with no signed-in session.

Fallback if that is not possible: a 20-second demo with an A/B switch between a plain crossfade and the SelectaDJ blend. That needs the owner to supply tracks we have the rights to publish. Never autoplay sound. Needs its own SELECTA_FLAGS flag; with it off the page is as now.

2026-11-29, built (flag `cloud.try_blend`, on by default). The check asked for came out yes: the browser engine can analyse and blend two songs with nobody signed in. Nothing in `web/src/engine` or the parts of `web/src/dsp` it needs reads a flag, the network, an account or the browser's storage, so no fallback demo and no demo tracks were needed.

How it works (`web/src/cloud/try/`): the visitor chooses two files; `blendEngine.ts` builds the same engine a member's mix plays through, the way the Listening Room builds its own (context, probe, limiter, scheduler and speaker from `engine/`, each song's level from `engine/level.ts`, and `dsp/seamProvider.ts` with the move set to auto, so `dsp/seamScript.ts` picks it). There is no second analyser. What differs signed out: the files are read with `file.arrayBuffer()` and nothing is requested, uploaded or stored; the worker calibration members keep between visits is measured again for the page and held in memory; the device picks the move, as it does for every account whose planner is not asked.

What the visitor is told: the move chosen and the engine's own reason for it (the same words Listen shows), the two tempos the seam provider measured, the two keys as measured by the Harmonic matches profile, and where the songs join. The move is picked from tempo and beat, not key, and the page says so. A pair that could only be faded is called a fade, with the reason, and a device limit is never blamed on a song. Sound starts only from the Play press; it plays 12 seconds before the blend, the blend and 10 seconds after, then stops.

Not checked by a person yet: how it sounds and behaves in real browsers (Chrome, Safari on a phone, Firefox). The coordinator's browser pass covers this. Two decoded songs are held in memory while the page is open, which is the same cost as playing them in a mix.
