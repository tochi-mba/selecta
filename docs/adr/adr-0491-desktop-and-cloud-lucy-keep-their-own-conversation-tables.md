# ADR-0491 - Desktop and Cloud Lucy keep their own conversation tables

- **Decision:** Proposed (to-do clear, lane lucy, 2026-12-06). It recommends no change, so nothing waits on it; accepting the record is the owner's call.
- **Implementation:** Nothing to build. No table, migration or route changes.
- **Independent verification:** Not applicable.
- **Programme/date/baseline:** To-do clear; 2026-12-06; branch `feat/todo-clear`. Answers to-do T-20261126-83c2.
- **Existing ADR owners:** ADR-0476 (Lucy in Cloud), ADR-0490 (one Lucy runtime), and the Desktop engine store's Lucy tables (`docs/engineering/engine-store-lucy.md`). Their decisions stand.
- **Source touchpoints (read, not changed):** `src/selecta/lucy/schema.py` and `src/selecta/engine_store/lucy/` with migration `lib0011lucy` (Desktop); `src/selecta/lucy/cloud_schema.py`, `cloud_plan_schema.py`, `cloud_action_schema.py`, `src/selecta/taste/schema.py` (`lucy_cloud_memory`) with migration `bf0476lucy01` and later ones (Cloud).

## Question

Should Desktop Lucy (`lucy_*` tables in the library) and Cloud Lucy (`lucy_cloud_*` tables in the multi-tenant database) share one set of conversation tables: first conversations, turns, messages and events, then perhaps proposals?

## Evidence (2026-12-06)

| Table | Desktop (`lucy_*`) | Cloud (`lucy_cloud_*`) | Same shape? |
| --- | --- | --- | --- |
| conversations | id, title, scope, proposal_id, parent_id, branched_from, archived, next_seq, pruned_through, ISO text times | workspace_id, id, user_id, title (200), scope, archived, last_user_text, epoch times | Close: Cloud adds the tenant and owner and drops branching and pruning |
| turns | client_id, seq, text, expected_revision, selection, status | the same core, plus workspace_id, run_id, device_id, device_name | Close |
| messages | seq, role, turn_id, run_id, content, status, revision_id, meta | the same, keyed by workspace_id | Yes but for the tenant key |
| events | conversation_id, v, type, turn_id, run_id, plan_id, step_id, payload | the same without `v`, keyed by workspace_id | Yes but for the tenant key |
| proposals | a pointer row, immutable `lucy_revisions` snapshots, `lucy_approvals` tokens and `lucy_commits` records that make a draft | one row per revision with catalogue song ids, `current`, saved to a recipe revision (`saved_mix_id`, `commit_key`) | No: different models |
| other | `lucy_runs`, `lucy_memory`, `lucy_permissions`, `listening_events` | `lucy_cloud_plans`, `lucy_cloud_actions`, `lucy_cloud_traces`, `lucy_cloud_memory`; runs are the AI gateway's `ai_runs` | No |

Where they live decides more than their columns:

- The Desktop tables are in the person's own library file (SQLite, or the engine store behind `library.store`). A backup is that file, so Lucy travels with it, and nothing leaves the machine.
- The Cloud tables are in PostgreSQL with the forced workspace policy (row-level security on `workspace_id`), read by many workspaces through one process, and exported by `routes/cloud_export.py`.
- No conversation moves between the two today, and no feature asks for that: a Desktop account and a Cloud account are separate, and Lucy's conversations are not part of moving a library to the cloud (ADR-0489).
- The shared part that matters already exists one level up: ADR-0490's `lucy.core` (one bundle per profile, the event names, the card words, the routing) gives both the same behaviour without sharing a row.

## Decision (proposed)

Keep the two sets of tables. Share code, not tables:

1. **No merged schema.** One table set would have to be both a single-user SQLite file and a row-level-secured multi-tenant PostgreSQL table, so either the Desktop carries a meaningless `workspace_id` and `user_id` everywhere or Cloud loses its tenant key. Neither buys a user anything.
2. **Proposals stay apart.** The Desktop's immutable revisions with approval tokens and the Cloud's revision rows saved to recipes are different models of saving; joining them would change what Save does on one side, which this record must not.
3. **Share the shapes in code where it pays.** When a change touches both (an event type, a message status, a meta field), it is defined once in `lucy.core` and both stores read it, as ADR-0490 already does for the event and card names.
4. **Copy nothing.** No conversation is copied between the two. If a feature ever needs it (say, bringing Desktop conversations into a new Cloud account), that is its own record, with the owner's say on copying any conversation, an export from one side and an import on the other, and Cloud Lucy's behaviour unchanged.

## Rejected alternatives

- **One shared set of four tables now.** It changes two working stores, two migrations and Cloud's row-level security for no user outcome; the to-do itself says Cloud Lucy's behaviour must not change.
- **A shared proposals table.** The two save paths differ in kind (a draft from an approval token versus a recipe revision); see point 2.

## Revisit when

A feature needs one conversation readable on both sides, or the Desktop library itself moves into the multi-tenant database. Then the four close tables are the starting point, as the evidence table shows.
