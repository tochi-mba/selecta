---
id: T-20261203-e377
title: Make the ambient background move with the hosted dock and remote playback
area: shell
status: done
priority: normal
who: claude
created: 2026-12-03
source: ambient background review 2026-12-03
commit: b29b93c6
---

The ambient background only moves where the player has analyser taps (the local engine). Through the hosted dock's audio element, or when the music plays on another device, feel/beatBus.ts gets no frames and the layer holds still: it keeps the song's colour but does not drift or swell. Good: the hosted dock feeds the bus (a MediaElementSource analyser, or the song's analysed loudness and beat grid on the song clock), so the background moves wherever the music plays here.

2026-12-06: lane ui. Chose the song clock over a MediaElementSource (which would reroute the hosted dock's audio through Web Audio and needs CORS on every signed audio URL). Where the frame source has no taps or spectrum, feel/beatBus.ts runs clockFrame: the ambient layer drifts at a steady level set by the playing song's analysed energy (useMusicFeel publishes it), and each beat of the analysed grid the Listen page sets (setBeatGrid) pulses the chrome and swells the layer as the song clock passes it, downbeats strongest, never across a seek, under the same three-a-second cap and output delay. No grid, no pulse; paused, Still and reduced motion hold still as before. Flag app.feel_ambient_clock (app.json, requires app.feel_ambient); off is the old stillness. Tests: feel/beatBus.test.ts (three new, and the old idle test now names the flag off). Browser check for the lead: play a hosted account's mix and watch the background drift on Library, and swell on beats on Listen; and with the music playing on another device. docs/flags.md needs regenerating.
