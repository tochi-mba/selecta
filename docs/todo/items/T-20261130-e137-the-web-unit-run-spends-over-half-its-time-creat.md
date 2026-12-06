---
id: T-20261130-e137
title: The web unit run spends over half its time creating jsdom; vmThreads halves it but three files fail
area: ci
status: done
priority: high
who: either
created: 2026-11-30
source: web optimisation sweep 2026-11-30 (branch perf/sweep-web)
commit: ceeb038f
---

Measured on this PC on a 40-file sample (every 17th test file, 295 tests): pool forks (the default) 60.3 s, of which vitest says 58% is environment; threads 50.4 s; vmThreads 26.9 s; vmForks 29.3 s. Three more 40-file samples under vmThreads took 16 to 24 s each and showed what breaks: src/media/audioIdentity.test.ts and src/devices/playbackProtocol.test.ts fail because crypto.subtle is undefined inside the vm context (5 tests), and nothing else failed in the 161 files tried (src/cloud/CloudApp.signInAgain.test.tsx failed too, but it failed the same way under forks: a one-second wait on a cold import, fixed since on perf/sweep-web). 528 files were not tried, on purpose (no whole-suite runs locally). Good looks like: src/test/setup.ts gives the vm context Node's webcrypto when crypto.subtle is missing, web/vitest.config.ts sets pool: 'vmThreads' (with vmMemoryLimit if CI memory grows), and one CI run of the whole suite on the pull request confirms it. Expected saving: about half of the five-minute unit step.

2026-12-06: Found settled in the 6 Dec to-do check: ceeb038f set pool vmThreads (web/vitest.config.ts:6) and b8b2f7f2 gave jsdom Web Crypto and streams (web/src/test/setup.ts).
