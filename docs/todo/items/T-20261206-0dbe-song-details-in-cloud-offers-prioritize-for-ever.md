---
id: T-20261206-0dbe
title: Song details in Cloud offers Prioritize for every song, with the computer app's reason
area: library
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane ui, 2026-12-06
commit:
---

views/SongDetails.tsx shows Prioritize whenever library.priority is on, with the title 'Prioritized songs are analysed first and their stem windows are protected from cache cleanup'. In Cloud a priority only makes this device measure a song it has yet to measure (cloud/deviceMusicLibrary.ts, measuringControl.ts), and the Library row offers it only then (views/Library.tsx measuresFirst: cloud.browser_harmonic, the song here, not measured). Good looks like: the sheet offers Prioritize under the same rule as the row, and its title says 'Measured first on this device, before the other songs still waiting' in Cloud; the computer app's title stays word for word. Found while fixing the Cloud glossary (T-20261129-3eee).
