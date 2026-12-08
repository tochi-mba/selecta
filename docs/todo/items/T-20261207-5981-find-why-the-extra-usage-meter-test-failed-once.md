---
id: T-20261207-5981
title: Find why the extra-usage meter test failed once on CI
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane py-homes, 2026-12-07
commit:
---

tests/test_lucy_cloud_usage_extra.py::test_the_meter_has_the_extra_line_only_while_a_balance_exists[plans-sqlite] failed in the 'Cloud / PostgreSQL for the other cloud-engine tests' job (job 146352529043, head 7926800e9, 02:32 UTC on a Monday): after spending the week, confirming the pack and asking once, the pack still showed 100 of 100 left. The same test passes locally on that commit, alone, three times in a row, and with its whole file. The route changes in 318c8b61b only moved how the caller is found. Good: find what the CI run did differently (the week's start on a Monday, test order with the Postgres files) and make the test or the meter deterministic.
