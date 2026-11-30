---
id: T-20261130-34ea
title: Check the Service health alerts reach the operator from the maintenance service
area: infra
status: open
priority: normal
who: either
created: 2026-11-30
source: feat/observe (Service health page)
commit:
---

The Service health alert rules (memory, slow requests, restarts, browsers unreachable) are raised by the maintenance leader's service_health task and mailed by operator_alerts, both in selecta maintain. Without the maintenance service running on staging and production the page still shows each rule's state on every read, but no platform alert or email is raised. Confirm the maintenance service runs there and SELECTA_ALERT_EMAIL is set, then check one rule end to end (for example SELECTA_HEALTH_UNREACHABLE_EPISODES=1 on staging for an hour).
