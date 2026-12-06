---
id: T-20261129-50b5
title: Cloud first run: show the findings list where measuring happens, with the account's lyric links and harmonic matches
area: shell
status: done
priority: normal
who: claude
created: 2026-11-29
source: T-20261126-7a23 build, PR #172
commit: eca5cbfb
---

The live findings list (flag library.live_findings) is built. On a computer it shows on Getting your songs ready and in the Workspace's analysis panel, fed by the server (tempo and key of the songs analysed most recently, lyric links, harmonic matches, pairs whose keys and tempos fit). In Cloud it shows with Connect music (Library, Workspace, the empty Library), fed by cloud/findingsFeed.ts each time the device profiler finishes a song.

Left for Cloud: (1) the import itself measures nothing musical and the profiler waits for the import to end, so the getting-started steps (cloud/onboarding/steps.tsx, VerifyStep) show counts only; show the list on the finish step and on Make a Mix while songs are still being measured. (2) The Cloud list names only what this device measured and pairs whose keys fit. Add the account's lyric links (GET /links, needs discover.word_links, which waits on the lyric licence) and harmonic matches (GET /discoveries) without starting a sweep from a passive list: the Harmonic matches page's read also asks the account to sweep.

2026-12-06: lane ui. cloud/MeasuringFindings.tsx draws the live findings list on the getting-started finish card (measuring starts once the import ends) and on Make a Mix while this device is still measuring (tonalActivity not idle). The account's harmonic matches join it, two at most, from GET /discoveries?limit=3 once a visit with accountDiscoveriesOn (findingsFeed.ts noteAccountMatches), which starts no sweep. Lyric links are left out on purpose: word links wait on the lyric licence (discover.word_links). Tests: cloud/findingsFeed.test.ts, cloud/MeasuringFindings.test.tsx, OnboardingSpine.test.tsx. Browser check for the lead: a first run on a fresh account, finish card and Make a Mix while measuring.
