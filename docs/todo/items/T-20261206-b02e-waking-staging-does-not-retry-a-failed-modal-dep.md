---
id: T-20261206-b02e
title: Waking staging does not retry a failed Modal deploy
area: infra
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do triage, 2026-12-06 (scripts/cloud_power.py wake)
commit:
---

scripts/cloud_power.py wake() sets deploy_tag only when the newest successful main image differs from the API's last deployed Render tag, and .github/workflows/cloud-power.yml runs the Modal deploy only inside that branch. So if Render deployed but the Modal deploy failed, a later wake sees Render current and never deploys the workers again: staging runs new API code against old workers until the next merge. Good looks like: wake compares the Modal app's deployed version (or a marker the deploy step writes) with main as well, and deploys the workers on its own when only they are behind; a test in tests/ for the decision.
