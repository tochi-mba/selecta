---
id: T-20261206-a201
title: A seam's fallback order depends on which other seams of the mix finished first
area: local-app
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane flagproof, 2026-12-06
commit:
---

seams.py _best_move orders fallback moves with fallback_order(..., used=self.mix_moves()), and mix_moves counts the mix's seams that are ready now. So the same mix rendered twice can try moves in a different order when its seams finish in a different order (seen in the T-20261206-0398 kill test: after a restart the second seam finished first, so the first seam tried bass_swap_blend before filter_sweep and its tried list came out empty). The audio matched that time, but two different passing moves could be chosen. Good: the order a seam tries its fallbacks depends only on the mix as planned (for example the moves planned for the seams before it), not on render timing; a test renders the same mix's seams in both orders and gets the same choices.
