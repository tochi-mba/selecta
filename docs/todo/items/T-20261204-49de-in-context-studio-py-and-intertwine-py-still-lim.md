---
id: T-20261204-49de
title: in_context, studio.py and intertwine.py still limit whole clips
area: library
status: doing
priority: normal
who: owner
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Only render() limits the overlap span (C12). Good: every path limits the same span so clip edges equal the songs.

2026-12-06, lane engines: built behind `render.limit_span_everywhere` (Transitions, off). On, a
preview or listening reel (`in_context`, and the browser's `inContext(..., { asPlayed: true })`)
joins the songs to the clip as the player does, limiting nothing again, and the two old whole-clip
mixes (`studio.render_shape` without the stem cache, which the cloud's Studio worker still plays,
and `intertwine.render_intertwined` with One engine off) let their limiter go at each end, so
their ends are the songs, as `render()` has done since C12. Measured on the synthetic golden songs:
at their own level the whole-preview limiter moved them by under 0.01 dB (none around a cut or an
echo out); a song playing 5 dB hot it turned down by up to 4.1 dB in the preview, where the mix
plays it as it is. Tests: tests/test_render.py, tests/test_one_engine_stems.py,
web/src/dsp/render/limitSpan.test.ts.

The owner's listen (the last step): make the same reel twice, `selecta reel --words 0 --seed 7
-o reel-limit-off`, then with `SELECTA_FLAGS=render.limit_span_everywhere`, `selecta reel --words 0
--seed 7 -o reel-limit-on`. In each transition, listen to the song before it and the song after
it: with the flag on they should sound exactly as loud as they do in a mix, with no dip or lift at
either join, and a song that plays hot should sound as loud in the reel as in the mix. If a Studio
shape has been made in the cloud, play its joins with the flag on too: the level should hold at
both ends. If it sounds the same or better, the flag's default goes on.

2026-12-06: Built and measured behind render.limit_span_everywhere (off); the owner's listen is written above. Turn the default on if the reels sound the same or better.
