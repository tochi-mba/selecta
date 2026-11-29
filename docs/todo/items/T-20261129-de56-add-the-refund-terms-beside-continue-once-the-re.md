---
id: T-20261129-de56
title: Add the refund terms beside Continue once the refund policy is published
area: billing
status: open
priority: normal
who: claude
created: 2026-11-29
source: T-20261126-6a1b, docs/research/worth-paying-for.md section 3.8
commit:
---

Plan & billing now says how cancelling works beside the Continue button (flag billing.cancel_terms, CANCEL_TERMS in web/src/cloud/Billing.tsx) and deliberately says nothing about refunds, because no refund policy exists yet. This waits on the legal pages item T-20261124-c389 (owner). When the refund policy is published at a real address: add its one-line summary beside the cancel line, link the policy, keep it outside the versioned consent wording unless the lawyer says it belongs inside (then the consent version moves, docs/saas/08-billing.md), and add the on and off tests next to the cancel line's in web/src/cloud/Billing.planCards.test.tsx. Never state a refund term the published policy does not contain.
