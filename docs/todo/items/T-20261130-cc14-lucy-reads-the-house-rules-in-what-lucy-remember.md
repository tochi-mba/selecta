---
id: T-20261130-cc14
title: Lucy reads the house rules in What Lucy remembers, then that card turns on
area: lucy
status: done
priority: high
who: claude
created: 2026-11-30
source: PR #210 taste and rooms lane, 2026-11-30
commit: 7953ea18
---

Settings has a What Lucy remembers card (flag learning.lucy_memory, web/src/cloud/TasteSettings.tsx) over GET/POST/DELETE /api/taste/memory, which keeps house rules in lucy_cloud_memory. TasteSnapshot.to_lucy_seed already carries house_rules, but Cloud Lucy's turns do not send them yet (lucy/cloud_seeds.py _taste reads favourites and skips only), so the flag ships off. Good looks like: Lucy's turn sends the active house rules (a notice in $taste or the system prompt), a test that adding and forgetting a rule changes what is sent, GET /api/lucy-cloud/memory names them, then learning.lucy_memory default on and T-20261129-457a closed.

2026-11-30: Lucy side done: house rules in the turn's system block, memory.facts and memory.remember, GET /api/lucy-cloud/memory names them, all while learning.lucy_memory is on. Turning that flag on by default is T-20261130-c14a (learning.json is the Taste lane's file).
