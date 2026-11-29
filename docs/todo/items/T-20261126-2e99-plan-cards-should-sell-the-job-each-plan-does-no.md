---
id: T-20261126-2e99
title: Plan cards should sell the job each plan does, not a list of allowances
area: billing
status: done
priority: high
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: b02528c9
---

web/src/cloud/Billing.tsx sells Standard as 'More from Lucy' and Premium as 'Rooms and Lucy Advanced', then lists allowances. The Devices line is the same on both paid plans, so it adds length without telling them apart. People buy what fits a job (Jobs to be Done; worth-paying-for.md section 3), and tiers split by features people cannot value underperform.

Good looks like: Standard as 'your own DJ, planning with you'; Premium as 'host the night: guests request, you stay in charge'. Lucy stays a level line (ADR-0485: no turns, no model names). Lines that are the same on every plan move to one shared 'every plan includes' line, which also says the transitions themselves are on every plan, Free included.

2026-11-29, built (flag `billing.plan_jobs`): Standard's card leads with "Your own DJ, planning with you" and Premium's with "Host the night: guests request, you stay in charge", each only where the account can see what does the job (Lucy for Standard, Rooms for Premium; otherwise the card keeps its old headline). Lucy stays one level line. The Devices line left both cards for one line under them: "Every plan includes the transitions themselves, on Free too, and signing in on up to 10 devices, playing on one at a time." Devices are only named where the account has them, and a test holds the numbers to `src/selecta/billing/plans.py`. Standard and Monthly are still chosen to begin with, and the checkout summary repeats the chosen plan's job. With the flag off the cards read exactly as before. Tests: `web/src/cloud/Billing.planCards.test.tsx`. Commits f07f2b40 (first pass), 16d2a016 (corrections), 26e64bb4 (tests).
