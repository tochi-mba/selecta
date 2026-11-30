---
id: T-20261130-88ce
title: Metered Lucy turns ignore the turn's kind when the map routes by it
area: lucy
status: open
priority: normal
who: claude
created: 2026-11-30
source: PR #210 phase 4
commit:
---

gateway._enforced_route routes every metered turn (lucy.usage_windows) as an everyday turn, so with lucy.hybrid_routing on, a Premium account on the session and week meter is answered by Sonnet even for a deep plan, never Opus. Good looks like: the enforced path routes by the turn's own class (or the routed map's everyday class is chosen on purpose for metered accounts), with a test on both meters.
