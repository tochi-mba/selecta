---
id: T-20261124-7d84
title: Move the report-only Content-Security-Policy to enforced after a week without reports
area: security
status: open
priority: high
who: either
created: 2026-11-24
source: docs/engineering/product-audit.md gap 7
commit:
---

web/public/_headers sends the full policy as Content-Security-Policy-Report-Only. After a week of real use with no reports for our own pages, move that line into the enforced Content-Security-Policy (and optionally add a report endpoint). Good: the policy blocks, and nothing on our pages breaks.

2026-12-06: Triage 2026-12-06: Claude can edit web/public/_headers; the owner only has to say the week has passed with no reports.

2026-12-06: Repo half done in 0d7101af: browsers now send the report-only policy's reports to POST /api/csp-report on both API hosts (report-uri in web/public/_headers; flag cloud.csp_reports, on by default; src/selecta/csp_reports.py), and each API counts only its own site's reports on selecta_csp_reports_total{directive,blocked}. Enforcing stays off. The quiet week starts the day 0d7101af is live on staging (the Pages site and the API), at the earliest Monday 2026-12-07 when staging wakes, so the earliest it can end is Monday 2026-12-14. Left: during that week read selecta_csp_reports_total (and the API log lines starting csp.report); blocked=extension is a browser extension and does not count. With no reports for our own pages, the owner says so and Claude moves the Report-Only policy into the enforced Content-Security-Policy line (keeping report-uri) and runs web/src/securityHeaders.test.ts.
