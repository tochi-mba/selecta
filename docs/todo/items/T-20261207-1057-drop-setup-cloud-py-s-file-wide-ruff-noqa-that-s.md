---
id: T-20261207-1057
title: Drop setup_cloud.py's file-wide ruff noqa that suppresses nothing
area: ci
status: open
priority: later
who: claude
created: 2026-12-07
source: smell audit second pass, lane lint, 2026-12-07
commit:
---

setup_cloud.py line 2 has '# ruff: noqa: E501', which RUF100 reports as unused. It sits outside src, tests, tools and scripts, so the lint lane left it. Good: the line removed and 'ruff check . --extend-select RUF100' clean.
