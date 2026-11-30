---
id: T-20261130-dac9
title: Set SELECTA_MEMORY_LIMIT_MB on the API services
area: infra
status: open
priority: high
who: owner
created: 2026-11-30
source: feat/observe (Service health page)
commit:
---

The Service health page judges memory against SELECTA_MEMORY_LIMIT_MB, else the container's cgroup limit, else 512 MB. Set SELECTA_MEMORY_LIMIT_MB on the staging and production API services to the instance's real memory (512 for Render Starter), so the 85% alert means what it says. Optional: SELECTA_HEALTH_RESTARTS_PER_HOUR and SELECTA_HEALTH_UNREACHABLE_EPISODES to change the alert thresholds (defaults 3 and 20). Done when the page's Memory now says the limit came from SELECTA_MEMORY_LIMIT_MB.
