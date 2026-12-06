---
id: T-20261129-072f
title: Cloud Lucy's step cards draw no mini view
area: lucy
status: done
priority: later
who: claude
created: 2026-11-29
source: making lucy.cloud_plans the default, 2026-11-29
commit: 0d77d4be
---

A Cloud step card shows its title, whether it worked, a count and a plain sentence. It draws nothing of what the step found, because Cloud's bundle gives its cards no visual (cloud_ops builds Builder('cloud') with none), so cloud_cards sends every card as the plain kind. The desktop's cards show the songs a search found and a proposal's size.

Good looks like: Cloud's bundle has a visual callback, made from the step's own typed result, for the three kinds people would use: a search or pick shows how many matched and the first few songs; the current mix shows its songs in order; a proposal shows its number of songs and its length. cloud_cards.family already keeps a card's own family once it has something to draw. Song titles are the person's own data and already travel in the Your mix pane, so nothing new leaves the account. Tests: the visual for each kind in tests/test_lucy_cloud_cards.py, and the page's cards in web/src/lucy/planPath.test.tsx on a fresh recording.

2026-12-06: Found settled in the 6 Dec to-do check: src/selecta/lucy/cloud_ops.py:669 builds step cards with Builder(cloud, visual=_visual); tests/test_lucy_cloud_plans.py checks it.
