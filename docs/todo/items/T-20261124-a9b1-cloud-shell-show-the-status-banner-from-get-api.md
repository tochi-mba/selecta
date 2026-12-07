---
id: T-20261124-a9b1
title: Cloud shell: show the status banner from GET /api/status-banner
area: admin
status: done
priority: high
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 915448b0
---

The console publishes the banner and the public endpoint returns it; the customer-side slot in the Cloud shell is not built (shell area).

2026-12-06: StatusBannerLine in CloudShellNotices behind cloud.status_banner; web/src/cloud/StatusBannerLine.test.tsx passed (4), CloudShell tests passed
