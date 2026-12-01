---
id: T-20261130-8aa4
title: Decide on the paid evaluation for Lucy's routing by kind of message
area: lucy
status: done
priority: normal
who: owner
created: 2026-11-30
source: PR #210 phase 4
commit: aaec1026
---

Routing Cloud Lucy by kind of message (quick on Haiku at low effort, everyday and planning on Sonnet, deep plans on Opus for Premium) is built behind lucy.hybrid_routing, off by default. Before it can be the default, the 72-case evaluation must pass the ADR-0490 gates on it (passes at least 70/70/67, cost per case at most 0.0010/0.0110/0.0275 USD) and the price baseline must be measured again (ADR-0487 rule 10). One repeat per plan of the one-model baseline and the routed run is estimated at about 4.5 USD (hard budget caps add up to 6.80 USD). Commands: tools/lucy_eval.py --plan <plan> --label plans-one-model, then --flags "+lucy.hybrid_routing" --label hybrid --gate <baseline results.json>. Good looks like: gates pass, then the default flips and tests/fixtures/lucy_price_baseline.json is rewritten with the report.

2026-12-01: Owner approved and the eval ran 2026-11-30 ($3.86): Premium moved to routing by turn class, Standard stays on one model. docs/verification/2026-11-30-lucy-premium-routing.md
