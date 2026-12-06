---
id: T-20261124-5f97
title: Make pip-audit a required CI check once it is green
area: ci
status: open
priority: normal
who: owner
created: 2026-11-24
source: docs/engineering/product-audit.md area L, docs/ci.md
commit:
---

The python-advisories job runs pip-audit and verify reports it but does not require it. Once it has been green, add it to the checks verify requires.

2026-12-06: Triage 2026-12-06: a workflow edit Claude can make.

2026-12-06: 2026-12-06, lane ci: 'Python / dependency advisories (pip-audit)' has passed on every PR #238 run today (runs 47641367273 to 47654518729, about 12 in a row). The owner's step, on GitHub: Settings, Branches (or Rules, Rulesets), the rule for main, 'Require status checks to pass', add 'Python / dependency advisories (pip-audit)' beside verify, Save. The other way, a workflow edit, is: in .github/workflows/test.yml verify step add 'test "$ADVISORIES_RESULT" = success' after the CLOUD_REST line and drop '(not required)' from its echo, and in docs/ci.md drop 'not yet required' and '(except Python advisories)'; that edit was left to the owner too, since making a check required is their call.
