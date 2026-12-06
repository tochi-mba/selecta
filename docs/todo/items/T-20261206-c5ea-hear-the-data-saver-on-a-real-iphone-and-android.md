---
id: T-20261206-c5ea
title: Hear the data saver on a real iPhone and Android phone, then turn cloud.data_saver on
area: storage
status: open
priority: normal
who: owner
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

The data saver stream (T-20261125-5dc9, flag cloud.data_saver, off) plays the songs next to a cloud transition, and the transition, from Opus copies at 160 kb/s instead of lossless FLAC on mobile data. It needs a real phone and ears, which no test can stand in for. On staging with the flag on for your account: (1) on an iPhone (Safari), Settings, Data & privacy, Data saver, choose Always; play a cloud mix with at least three cloud transitions; listen at each join for a click, a gap or a doubled beat, and check the song still starts and ends where it should. If Safari cannot decode Ogg Opus the mix simply plays lossless (the probe in web/src/cloud/liteProbe.ts), so also say whether data use dropped (Settings, Mobile Data on the phone). (2) The same on an Android phone in Chrome on mobile data with the choice left on Automatic. (3) If both sound right, turn cloud.data_saver on (default true in src/selecta/flags/cloud_shell.json, with what you heard written into its about). If a join clicks, file it with the mix and the second it happened.
