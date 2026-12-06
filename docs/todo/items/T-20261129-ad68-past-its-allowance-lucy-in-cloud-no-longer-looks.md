---
id: T-20261129-ad68
title: Past its allowance, Lucy in Cloud no longer looks for a message's words when she cannot read it
area: lucy
status: done
priority: normal
who: claude
created: 2026-11-29
source: making lucy.cloud_plans the default, 2026-11-29: the plain path's built-in answer against cloud_builtin
commit: 9ad9f573
---

With no model to answer (allowance used, a limit reached, no model reachable), the older built-in answer always searched the library for the words of the message and listed up to five songs. The built-in planner of the plan path (src/selecta/lucy/cloud_builtin.py) does much more when it can read the request (it proposes a mix, adds, removes, counts), but a message its rules cannot read gets the help sentence and no search. A bare name is the plain case: 'Burna Boy' on its own, or 'something by Sade for tonight', used to come back with the songs found and now comes back with what Lucy can follow right now.

Fixed already in the same change: a plain 'play Rema' is read as 'play some Rema' (she says she cannot start playback and lists what the library has).

Good looks like: when the rules read nothing and the message is short, the planner searches for its words through the same plan step it uses for 'do I have', and when something matches says so before the help sentence; when nothing matches it says only the help sentence, as now. Deterministic, no model, covered in tests/test_lucy_cloud_builtin.py beside the other rules.

2026-12-06: lane lucy: a short message the built-in planner's rules cannot read (six words at most, no mix word, no play request) runs the same tracks.search step as do I have; matches are listed before the help sentence, nothing found leaves only the help sentence. tests/test_lucy_cloud_builtin.py passes (new test for Burna Boy and something by Sade for tonight), SQLite and PostgreSQL.
