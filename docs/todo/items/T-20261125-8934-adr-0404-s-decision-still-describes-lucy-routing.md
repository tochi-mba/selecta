---
id: T-20261125-8934
title: ADR-0404's Decision still describes Lucy routing from before the one-model-per-plan change
area: docs
status: done
priority: later
who: claude
created: 2026-11-25
source: ADR-0480 context and rule 3
commit: c4e2e5dc
---

docs/adr/adr-0404-lucy-ai-gateway.md Decision describes Standard on Haiku with a Sonnet allowance. The 2026-11-24 change to one model per plan is recorded in docs/saas/02 and CHANGES-2026-11 and now in ADR-0480 rule 3, but ADR-0404 itself was never amended. Good: a dated amendment in ADR-0404 pointing to ADR-0480, added by or with the owner since ADR-0404 is Accepted.

2026-12-06: Triage 2026-12-06: an ADR edit; nothing here needs the owner.

2026-12-06: A dated amendment under ADR-0404's starting-map line says it is superseded and points to ADR-0480 rule 3 (one model per plan, 2026-11-24), the 2026-11-30 Premium turn-class routing, lucy.hybrid_routing for Standard (off by default) and ADR-0490 phase 4, with src/selecta/ai/registry.py as the live map; checked against the code. ADR-0491 is about conversation tables and changes nothing. Status kept Accepted. Final commit c4e2e5dc.
