---
id: T-20261130-c14a
title: Turn What Lucy remembers on by default now that Lucy reads the house rules
area: lucy
status: open
priority: high
who: claude
created: 2026-11-30
source: PR #210 Lucy phase 5
commit:
---

Cloud Lucy's turns now carry the active house rules (cloud_seeds.house_rules in the system block), memory.facts and memory.remember read and keep them in lucy_cloud_memory, and GET /api/lucy-cloud/memory names them, all only while learning.lucy_memory is on. The flag lives in src/selecta/flags/learning.json (the Taste lane's file) and ships off. Good looks like: learning.lucy_memory default on, docs/flags.md regenerated, the Settings card checked in a browser, and T-20261129-457a closed.
