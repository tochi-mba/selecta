---
id: T-20261126-14ff
title: Port the drum pattern and swing arrays to the browser analysis
area: devices
status: done
priority: normal
who: claude
created: 2026-11-26
source: docs/engineering/device-analysis.md, rhythm_bars
commit: 29664d20
---

`features.rhythm_bars` (Python) adds `pattern_bars` and `swing_bars`; the recipe is in
docs/engineering/device-analysis.md ("Drum pattern and swing"). Port it in web/src/dsp/analysis,
send the pair with the facts (the Cloud accepts it as optional), make
tools/device_analysis_golden.py emit `patternBars` and `swingBars`, regenerate the fixtures and
check the port against them. Until then device-measured songs get no rhythm opinion.

2026-12-06: Triage 2026-12-06: half done. The browser analysis computes patternBars and swingBars (web/src/dsp/analysis/features.ts:294, b6ec6cb3) and sends them (web/src/cloud/factsWire.ts:115). Still open: tools/device_analysis_golden.py emits neither, so fixtures do not check the port.

2026-12-06: The analysis golden generator emits patternBars and swingBars; the port matches the Python to 2.2e-6 and 4.7e-10 on all six songs.
