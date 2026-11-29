---
id: T-20261126-6a1b
title: Before checkout, say plainly how cancelling and refunds work
area: billing
status: done
priority: high
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: b02528c9
---

Lenient, clearly stated return policies raise purchases more than they raise returns (Janakiraman et al. 2016 meta-analysis). Plan & billing (web/src/cloud/Billing.tsx) says 'you can change or cancel at any time' but not how, and says nothing about refunds. Good looks like: one short line by the Continue button, 'Cancel in two clicks from Plan & billing', plus the refund terms once the refund policy exists (legal pages item T-20261124-c389). No guilt-trip wording anywhere in the cancel path, and a library is never held hostage on downgrade.

2026-11-29, built (flag `billing.cancel_terms`): under the Continue button the page says "Cancel any time from this page, in the Stripe billing portal. Your plan runs to the end of the period you paid for, then you're on Free, and nothing in your library is deleted." Each part is what the code does (the portal configuration cancels at the period end, the plan is kept until then, Free deletes nothing; `docs/saas/08-billing.md` section 8.1 records it), and a test holds the line to the portal configuration and the billing chapter. The 14-day right stays in the consent form above it. "Two clicks" is not claimed, because the number of clicks in Stripe's portal is Stripe's.

Refunds: nothing is said, because no refund policy exists yet. That half of this item waits on the legal pages (T-20261124-c389, owner) and is filed as T-20261129-de56 so it is not lost. The line shows only where the billing portal is on, and with the flag off nothing is added by Continue. Commits f07f2b40, 16d2a016, 26e64bb4.
