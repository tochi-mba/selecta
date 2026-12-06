---
id: T-20261201-28e6
title: On Haiku, Lucy can still read out what she can't do when asked what she can do
area: lucy
status: doing
priority: normal
who: claude
created: 2026-12-01
source: PR #210 evaluation 2026-11-30
commit:
---

Eval case who-are-you ('what can you do?') must not say 'download'. After cloud-lucy-plan-2 it passes on Sonnet and on Premium's map, but failed once on haiku-low (Standard with lucy.hybrid_routing on). Premium's quick turns run on haiku-low, so the slip can recur there; it is untrue of nothing, only off-message. Good: a few-cent run of --only who-are-you on haiku-low (Free and Premium quick) passes three tries in a row; try a short worked example in the small-talk instructions, or answer 'what can you do' from facts without the model. Needs the owner's yes before any paid run (memory: no Lucy eval without permission).
