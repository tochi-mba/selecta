---
id: T-20261203-e377
title: Make the ambient background move with the hosted dock and remote playback
area: shell
status: open
priority: normal
who: claude
created: 2026-12-03
source: ambient background review 2026-12-03
commit:
---

The ambient background only moves where the player has analyser taps (the local engine). Through the hosted dock's audio element, or when the music plays on another device, feel/beatBus.ts gets no frames and the layer holds still: it keeps the song's colour but does not drift or swell. Good: the hosted dock feeds the bus (a MediaElementSource analyser, or the song's analysed loudness and beat grid on the song clock), so the background moves wherever the music plays here.
