---
id: T-20261206-a191
title: Split the Python functions of 150 lines or more the 6 Dec audit did not list
area: infra
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane smells-py, 2026-12-06
commit:
---

After T-20261206-5d1e split the audit's ten, a fresh count still finds functions of 150 lines or more that are not route installers: planner_core/beam.py plan_set (198), lucy/cloud_agent.py run_turn (163) and routes/cloud_export.py export_account (295, nested in install_routes). Good: each split into named steps where tests pin the behaviour (a before-and-after comparison of the planner's output, as 5d1e used for choose.py), or left whole with a one-line reason.
