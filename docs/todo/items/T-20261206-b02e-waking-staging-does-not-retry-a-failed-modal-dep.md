---
id: T-20261206-b02e
title: Waking staging does not retry a failed Modal deploy
area: infra
status: done
priority: normal
who: claude
created: 2026-12-06
source: to-do triage, 2026-12-06 (scripts/cloud_power.py wake)
commit: 4711de48
---

scripts/cloud_power.py wake() sets deploy_tag only when the newest successful main image differs from the API's last deployed Render tag, and .github/workflows/cloud-power.yml runs the Modal deploy only inside that branch. So if Render deployed but the Modal deploy failed, a later wake sees Render current and never deploys the workers again: staging runs new API code against old workers until the next merge. Good looks like: wake compares the Modal app's deployed version (or a marker the deploy step writes) with main as well, and deploys the workers on its own when only they are behind; a test in tests/ for the decision.

2026-12-06: 2026-12-06: wake asks GitHub whether the newest image's Modal step passed (main's deploy of that commit, or a wake since) and, when it did not, outputs workers_tag so cloud-power.yml checks that commit out and deploys the workers on their own; a behind API deploys both from the same commit. tests/test_cloud_power.py (43 passed, incl. test_a_wake_deploys_workers_left_behind_by_a_failed_modal_deploy and the workers_deployed cases).
