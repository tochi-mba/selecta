---
id: T-20261203-ccf6
title: Make the ambient tint visible in the light theme
area: shell
status: done
priority: normal
who: claude
created: 2026-12-03
source: ambient background review 2026-12-03
commit:
---

In the light theme the ambient tint (tokens.css --light-ambient-tint, oklch 0.95 0.035 hue / 0.6) sits about one lightness step from the page (rgb 245 242 233), so the song's colour barely shows; dark is clearly visible. Good: a light tint you can see at a glance on every page, still never under text, checked by screenshot in both themes.

2026-12-03: Fixed by the aurora pools (app.feel_ambient_aurora): light pools at L 0.8-0.86, chroma 0.1-0.13, alpha 0.45-0.55; checked by screenshot in light and dark on Listen.
