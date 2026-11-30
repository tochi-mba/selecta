# ADR-0490 - One Lucy runtime: WeftAI in Cloud and on the desktop

- **Decision:** Accepted (owner, 2026-11-29; the owner approved the plan).
- **Implementation:** 11/14 Implemented; 1/14 In progress (the evaluation: run partly, stopped by the owner); 2/14 Not started.
- **Independent verification:** 0/14 Verified.
- **Programme/date/baseline:** Lucy one runtime (LR); 2026-11-29; branch `feat/lucy-one-runtime`, pull request #187, merged from main at `a22bd7ff`. Switched on by default on branch `feat/plans-on`.
- **Priority / phase:** P1 / tasks 1 to 7 built, task 8 run partly. **Owner:** Unassigned. **Implementing PR/SHA:** #187 (`799584ce` is the first piece), #195, and `feat/plans-on` for the default.
- **Existing ADR owners:** ADR-0476 (Lucy in Cloud), ADR-0311 to ADR-0313 and ADR-0335 (local Lucy's run, registry and tests), ADR-0404 (the Lucy AI gateway), ADR-0481 and ADR-0484 (the allowance and the meter), ADR-0488 (room social features). Their decisions stay as written; the update notes in ADR-0476 and below say how this record changes one row.
- **Source touchpoints:** `src/selecta/lucy/core/` (new), `src/selecta/lucy/tools.py`, `tools_ops.py`, `proposal_ops.py`, `scope_ops.py`, `policy.py`, `agent.py`, `cloud_agent.py`, `cloud_tools.py`, `cloud_prompt.py`, `cloud_world.py`, `tools/lucy_eval.py`, `tests/lucy_eval/`.
- **Flag:** `lucy.cloud_plans` in `src/selecta/flags/lucy.json`, cloud mode only. **On by default since 2026-11-29, by the owner's decision** (the update below). Off, for one account by a rule or for a build with `SELECTA_FLAGS=-lucy.cloud_plans`: Cloud Lucy uses her older plain named tools, exactly as before.

## Context and evidence boundary

SelectaDJ has two assistants called Lucy: the one on the desktop and the one in Cloud. Only the desktop one used WeftAI, the owner's own MIT library (`weftai==0.7.0`). Cloud Lucy had six hand-written tools and a hand-typed prompt.

The hand-typed prompt let facts go stale. It said how many turns a plan gave, what things cost and that "Rooms are part of Premium", and those lines drifted away from the code and the price list they described (ADR-0480 and ADR-0484 record the same kind of fault for the usage meter).

ADR-0476 chose plain named tools for Cloud on purpose: a small model calls small schemas reliably, and the Free plan runs a small model with a one-cent cap per message. That reason is real and this record keeps it as a gate.

Local Lucy's single WeftAI tool is about 11,000 tokens of definition. It is also tied to the desktop: it reads the desktop database through `LucyCtx.lib()` and `app.connect()`, and it keeps state in the process (`policy.OPERATION_TIERS`, one `_runtime` per process in `tools.py`). Cloud serves many workspaces in one process, so none of that can be shared as it is.

This record states a decision and a plan. The code that exists on 2026-11-29 is the first piece of phase 1 (`src/selecta/lucy/core/`). Nothing here has been run against a live model yet; the evaluation baseline below was measured on the current plain-tool path.

## Decision

The owner decided on 2026-11-29 that both Lucys use WeftAI. The build is:

1. **One registry bundle per profile.** A profile is local, cloud or venue. Each is one `Bundle` built in `src/selecta/lucy/core/`: its operations, the permission tier of each, and the words on each activity card. No bundle keeps process-wide state, and operations read the world through a data port, not through the desktop database.
2. **Cloud gets a compact operation set.** `tracks.search` plus the standard operations (filter, count, countBy, first, pick, details); `mix.current`; `mixes.list`; `proposals.new`; `proposals.change`; and later `plans.list` and `account.me`. The local set stays larger.
3. **A fresh runtime and result store for every Cloud turn.** Nothing is shared across workspaces, and nothing outlives a turn.
4. **The "loose" schema dialect by default.** WeftAI's loose dialect is about a third the size of the strict one, which matters most to the small model.
5. **Proposal operations guard themselves.** They refuse an empty reference or a one-song reference on their own, and they are idempotent within a turn: the same call made twice, for example after a model step-down restarts the turn, writes once.
6. **Seeded names and results across turns.** A named result such as `$mix` is seeded before the model starts. Results are remembered across turns by saving names mapped to song ids in the message record, so a follow-up such as "make it shorter" can refer to the same songs.
7. **Product facts and "what Lucy can see" come from code.** Plan names, allowances, prices, what a plan includes and the list of things Lucy can read are generated from the same sources the product uses (ADR-0485), so they cannot go stale. The facts operations (`plans.list`, `account.me`) answer from them.
8. **A built-in planner with no AI.** An account past its allowance still gets a plain answer and a rule-based proposal from the bundle's operations, with no model call and no cost.
9. **Rollout behind `lucy.cloud_plans`.** A tier is switched on only when the evaluation gates below hold for it. If the small model fails them on Free, Free falls back to small named tools generated from the same registry, so the facts and the operations stay one thing.
10. **The old path is deleted** (the hand-written Cloud tools and prompt) once the gates have held on staging.

## Evaluation gates

A tier moves to the WeftAI path only when it meets all of these on the 72 cases in `tests/lucy_eval/requests.json`, run with `tools/lucy_eval.py`:

| Gate | Free | Standard | Premium |
|---|---:|---:|---:|
| Cases passed, of 72 (at least) | 70 | 70 | 67, and the no-songs case passes |
| Cost per case (at most) | $0.0010 | $0.0110 | $0.0275 |
| Invalid first plans (at most) | 5% | 2% | 2% |
| Model calls per case | down at least 15% on Standard and Premium | | |

Baseline on 2026-11-29 (plain tools): passes 70, 70 and 66; cost per case $0.00051, $0.0096 and $0.0239. A forced step-down test must also show no duplicate proposals.

## Update 2026-11-29: switched on for every plan, by the owner's decision

The owner decided on 2026-11-29 to switch the plan path on for every plan. Asked which plans, the answer was "Yes, all plans", and of the numbers below, "im sure its fine". `lucy.cloud_plans` is on by default from this date. This was the owner's call, made on part of an evaluation, and it sets aside decision 9 above for the rollout: no tier was held back until its gates passed, and Free was not moved to generated small named tools.

**What the decision was made on.** One evaluation of three repeats per plan, on prompt `cloud-lucy-10`, the plain tools against the plan path in the loose dialect with the trimmed operation set. The owner stopped it before it finished, so the totals are of the case runs that were made, not of three whole sets.

| | Free | Standard | Premium |
|---|---:|---:|---:|
| Passes, plain tools | 210 of 217 | 198 of 206 | 153 of 163 |
| Passes, plan path | 210 of 218 | 197 of 197 | 134 of 143 |
| Cost per case, plain tools | $0.00050 | $0.0094 | $0.0238 |
| Cost per case, plan path | $0.00057 | $0.0103 | $0.0252 |
| Model calls per case, plain tools | 2.33 | 2.43 | 2.63 |
| Model calls per case, plan path | 2.31 | 2.51 | 2.38 |

**What that shows, against the gates as written.**

- Passes did not drop: the share of case runs that passed is about the same on Free and Premium and higher on Standard. The passes gate is written for one whole set of 72, and these are part totals over three repeats, so it is neither claimed met nor missed.
- Cost per case is a little higher on the plan path on every plan, and inside each plan's limit in the table above ($0.0010, $0.0110, $0.0275).
- **The model calls gate was not met.** It asks for at least 15% fewer model calls per case on Standard and Premium. Standard went up (2.43 to 2.51) and Premium went down by about a tenth (2.63 to 2.38).
- Invalid first plans were not part of what the owner was shown, so that gate is not judged here.

**Recalibrated baselines.** The plain-tools rows above replace the baseline line as what a later run is compared with: they are three repeats on prompt `cloud-lucy-10`, where the earlier line was one run. They are part totals, and a full run is still owed (task 8).

**What stays true.** The older plain tools are still in the build as the way back (`cloud_tools.py`, `TOOL_SPECS`, the prompt `cloud-lucy-10`), and tests hold them to what they were with the flag named off (`tests/lucy_cloud_paths.py`, `tests/test_lucy_cloud_plans.py` and its recorded `flag_off_events.json`). Task 14 deletes them after one release with no rollback. No further paid evaluation is run without the owner's say; the runner now states which path a run took, and a run with no flags is the plan path (`tools/lucy_eval.py`).

**Made default properly, in the same change.** A step's result is written for the model, so its activity card now gets words written for a person (`src/selecta/lucy/cloud_cards.py`): no operation, field or step name, and no sentence that tells the model what to say. The practice Lucy of the development stack proposes on either path, and the built-in planner answers a plain "play Rema" as it answers "play some Rema".

## Update 2026-11-30: page context, seeds and routing by kind of message

PR #210 (phase 4 of the master plan). Each turn now carries the page's context (`src/selecta/lucy/page_context.py`, on both turn routes), and a Cloud plan-path turn is seeded with what the page shows, every id checked against the account first (`cloud_seeds`, flag `lucy.dj_tools`). `src/selecta/lucy/core/routing.py` asks two closed questions per turn on `weftai.decisions`, each behind a gate that fails open to an everyday turn on the common operations: which kind of turn it is (quick lookup, mixing and steering, whole-mix plan, deep plan, or a card rerun with no model), and which page slice of the bundle it is offered. The routed map (`registry.HYBRID_ROUTING`: quick on Haiku at low effort, everyday and planning on Sonnet, deep plans on Opus for Premium) is behind `lucy.hybrid_routing`, **off by default**: the evaluation gates above have not been run on it, and ADR-0487 rule 10 asks for a fresh price measurement before the default routing changes. Thinking stays on for every model; a quick route is cheap by its model and its effort. Under the session and week meter (`lucy.usage_windows`) the gateway routes every turn as everyday, so with the routed map on, Premium would reach Opus only off that meter (to-do filed).

## Alternatives considered

- **Keep two code paths.** Rejected: facts and tools drift, which is the fault this record exists to fix.
- **Reuse local's registry as it is.** Rejected: its size, its use of the desktop database and its shared process state.
- **Small named tools generated from the registry for every tier.** Rejected as the default, kept as the fallback for Free only (decision 9).
- **A database-backed result store.** Filed for later. Saving names mapped to song ids in the message (decision 6) covers follow-ups without a new table.

## Consequences and risks

- The model sees a larger tool definition than today's plain tools, so cost per message goes up unless the compact set and the loose dialect keep it inside the gates. This is why the gates are numeric.
- Hooks must never raise: a failing hook would end a turn that was going well.
- A model step-down restarts a turn. Idempotent proposal operations (decision 5) make that safe; the forced step-down test checks it.
- The cost cap must be checked before each model call, not after, or a longer tool loop can overspend a one-cent message.
- New dependencies are needed only for the later optional parts, for example `weftai-mcp`. The first phases add none beyond `weftai==0.7.0`.
- Local Lucy moves onto the core late (task 13), so the desktop app is not at risk while Cloud proves the design.

## Implementation checklist - 11/14 Implemented; 1/14 In progress; 0/14 independently Verified

1. **LR-0490-01 - Core bundle.** **Acceptance:** One bundle per profile in `src/selecta/lucy/core/`, with no process-wide state and operations reading through a data port. **Implementation:** Implemented for the core and its first profile; `src/selecta/lucy/core/bundle.py`, `port.py`, `cards.py` and `abort.py` (`799584ce`), and Cloud's bundle is built on them (`cloud_ops.bundle()`, a fresh runtime per turn from `Bundle.runtime()`). The local and venue profiles are tasks 13 and 10. **Evidence:** `tests/test_lucy_core_bundle.py`, `tests/test_lucy_core_cards.py`, `tests/test_lucy_core_golden.py`. **Independently Verified:** No.
2. **LR-0490-02 - Cloud operations.** **Acceptance:** `tracks.search` and the standard operations, `mix.current`, `mixes.list`, `proposals.new` and `proposals.change` over the Cloud data port; a fresh runtime and result store per turn; empty and one-song references refused; idempotent within a turn. **Implementation:** Implemented; `src/selecta/lucy/cloud_ops.py` (the operations) over `src/selecta/lucy/cloud_port.py` (the data port, one per turn; the same proposal twice in a turn writes once). **Evidence:** `tests/test_lucy_cloud_ops.py`; `tests/test_lucy_cloud_plans.py::test_a_step_down_mid_turn_makes_one_proposal_and_keeps_the_same_tool` and `::test_each_turn_has_its_own_runtime_and_store`. **Independently Verified:** No.
3. **LR-0490-03 - Evaluation aliases and metrics.** **Acceptance:** `tools/lucy_eval.py` records the gate numbers (passes, cost, invalid first plans, model calls per case, duplicate proposals) for both paths. **Implementation:** Implemented; `tools/lucy_eval.py`, `tools/lucy_eval_metrics.py`, `tools/lucy_eval_gates.py`, `tools/lucy_eval_report.py` and `tests/lucy_eval/aliases.json`. Each run states the path it asked for and the path its turns were admitted on. **Evidence:** `tests/test_lucy_eval_runner.py` (hand-written event lists in both paths' shapes, and one end to end run on each path with a scripted model). **Independently Verified:** No.
4. **LR-0490-04 - Split `cloud_agent.py` and add the flag.** **Acceptance:** The Cloud run loop is split so the tool path is one choice; `lucy.cloud_plans` is in `src/selecta/flags/lucy.json` and, off, the app behaves as before. **Implementation:** Implemented; the turn is `cloud_agent.py` (admission, the thread, settlement), `cloud_turns.py` (the model's loop) and `cloud_words.py` (her words); the path is chosen once at admission and pinned on the run. The flag is in `src/selecta/flags/lucy.json`, on by default since 2026-11-29. **Evidence:** `tests/test_lucy_cloud_plans.py::test_with_the_flag_off_a_turn_writes_exactly_the_events_it_always_did` (against `tests/lucy_cloud_plans/flag_off_events.json`, recorded from the code before the split) and `::test_with_the_flag_off_admission_pins_the_plain_tools_and_nothing_is_kept`; the plain path's own tests, which name the flag off (`tests/lucy_cloud_paths.py`). **Independently Verified:** No.
5. **LR-0490-05 - The plan path.** **Acceptance:** With the flag on, a Cloud turn binds the one WeftAI tool in the loose dialect and runs plans; cost is checked before each model call. **Implementation:** Implemented; `src/selecta/lucy/cloud_weft.py` (one `selecta` tool in the loose dialect, one plan per round, `$mix` seeded, named results kept between turns) and `src/selecta/lucy/cloud_cards.py` (the person's words on each card). On by default. **Evidence:** `tests/test_lucy_cloud_plans.py` (among them `::test_the_cap_is_checked_before_a_model_call_not_after` and `::test_the_tool_and_prompt_versions_are_pinned_at_admission`), `tests/test_lucy_cloud_cards.py`, `tests/test_lucy_cloud_default_path.py`, and the page's reducer on a recorded plan-path conversation (`web/src/lucy/planPath.test.tsx`). **Independently Verified:** No.
6. **LR-0490-06 - Facts operations and generated lists.** **Acceptance:** `plans.list` and `account.me` answer from the product's own sources; the prompt's facts and "what Lucy can see" are generated, with a test that fails if one is typed by hand. **Implementation:** Implemented; `src/selecta/lucy/cloud_facts_ops.py` (`plans.list`, `account.me`), `src/selecta/lucy/cloud_facts.py` (the one record of facts), `src/selecta/lucy/cloud_cansee.py` (what she can see, from the bundle's own collections and fields) and `cloud_prompt.plan_instructions`. **Evidence:** `tests/test_lucy_cloud_facts_ops.py`, `tests/test_lucy_cloud_cansee.py`, `tests/test_cloud_lucy_facts.py`, `tests/test_cloud_lucy_facts_owners.py`. **Independently Verified:** No.
7. **LR-0490-07 - Built-in planner.** **Acceptance:** An account past its allowance gets a plain answer and a rule-based proposal with no model call and no cost. **Implementation:** Implemented; `src/selecta/lucy/cloud_builtin.py`, run through the turn's own runtime (`PlanTurn.builtin`). **Evidence:** `tests/test_lucy_cloud_builtin.py`; `tests/test_lucy_cloud_plans.py::test_with_no_model_the_turn_still_runs_on_its_own_runtime_and_says_why`; the limits tests on the plan path (`tests/test_lucy_cloud_limits.py`). **Independently Verified:** No.
8. **LR-0490-08 - The evaluation run.** **Acceptance:** The 72 cases run on Free, Standard and Premium and meet the gates, or Free is moved to the generated small named tools. **Implementation:** In progress: run partly, stopped by the owner. Three repeats per plan were started on prompt `cloud-lucy-10` and stopped before they finished; the part totals are in the update of 2026-11-29 above. The model calls gate was not met, the passes gate cannot be judged on part totals, and the owner switched the plan path on for every plan on those numbers. A full run needs the owner's say. **Independently Verified:** No.
9. **LR-0490-09 - Staff trace.** **Acceptance:** Staff can see, for one turn, the plan the model wrote, each step's result and the cost, without the person's words reaching logs. **Implementation:** Not started. **Independently Verified:** No.
10. **LR-0490-10 - Venue operations.** **Acceptance:** A venue profile bundle with its own operations and tiers, sharing nothing with Cloud's. **Implementation:** Implemented on PR #210 (`fc571c4f`); `src/selecta/lucy/venue_bundle.py` is one `Builder("venue")` bundle: a typed `venueSongs` collection of its own, `venue.tracks.search` (capped at 200 songs), `venue.proposal.check` (a typed reference to zone songs), `venue.rules.suggest` (propose tier), read and propose tiers only, its own registry. The zone is read from the turn (`run.ctx.venue`), never from the model's input. It wraps the business zone host functions (`business/content/lucy_venue.py`); no venue Lucy turn runs on it yet. **Evidence:** `tests/test_lucy_contracts.py` (`::test_each_profile_has_its_own_tiers_and_shares_nothing`, `::test_a_zone_search_is_capped_and_the_zone_comes_from_the_turn`, `::test_venue_rule_suggestions_are_propose_tier_and_need_writes`, and every venue operation in the schema, field and reference tests). **Independently Verified:** No.
11. **LR-0490-11 - Room requests as data.** **Acceptance:** Room requests (ADR-0488) are readable by Lucy as data through an operation, and never as instructions. **Implementation:** Implemented on PR #210 (`88f5913f`, `89bb2c7a`), behind `lucy.dj_tools`; `src/selecta/lucy/cloud_requests.py` reads the account's own open room (a room id from the page is used only when it is the account's) and gives each waiting request as a catalogue song id, cleaned title and artist, votes and status, plus the room's anonymous vibe counts: never a guest's nickname, id, address or dedication. `room.requests` and `requests.songs` (with `requests.filter` and `requests.pick`) are offered only on a turn from the Rooms page (`cloud_ops.ROOM_ONLY`, the page slice of `core/routing.py`), so every other turn's tool text is unchanged, and the same turn is seeded `$requests` (`cloud_seeds`). **Evidence:** `tests/test_lucy_cloud_seeds.py::test_room_requests_are_songs_and_votes_never_who_asked`, `::test_a_room_that_is_not_the_accounts_is_never_read`, `::test_a_rooms_requests_are_read_and_proposed_through_operations`; `tests/test_lucy_core_routing.py::test_cloud_offers_room_operations_only_on_the_rooms_slice`. **Independently Verified:** No.
12. **LR-0490-12 - Contract tests.** **Acceptance:** Each operation's schema, caps, field errors and reference mismatch are tested, and the tier audit runs for every bundle (this also closes the gap noted in LU-335-01). **Implementation:** Implemented on PR #210 (`eebf913b`); `tests/test_lucy_contracts.py` runs, for every operation of the local, Cloud and venue bundles: the tier audit against each bundle's own tier map, a description and an object schema its own examples fit, a missing required field as a field error naming it, and a reference to a result of the wrong kind refused before anything runs (top level for every reference field, and the nested `move.from` of `proposals.change`); an unknown field on each bundle's songs saying which fields there are; and the caps: steps per plan on every bundle, 2 to 200 songs per Cloud proposal, 8 searches per step, 200 songs per zone search. **Evidence:** `tests/test_lucy_contracts.py` (219 cases, run 2026-11-30). **Independently Verified:** No.
13. **LR-0490-13 - Local Lucy onto the core.** **Acceptance:** `tools.py` builds its registry from a local bundle and keeps no module-level tier table or runtime; `tests/test_lucy_agent.py` still passes. **Implementation:** Implemented on PR #210 (`fc571c4f`); `tools.bundle()` is one `Builder("local")` bundle of the same operations in the same order, so the bound tool text is byte for byte what it was. `policy.OPERATION_TIERS` is gone: an operation made by `tools.define` carries its own tier, and `policy.tier_of` reads it or the local and venue bundles' maps. `tools.runtime(app)` makes a runtime per turn on a result store held by the app (one data home), so named results still outlive a turn there; the cards come from the core's hooks. **Evidence:** `tests/test_lucy_core_golden.py` (the pinned hashes unchanged), `tests/test_lucy_core_bundle.py::test_two_bundles_do_not_share_tiers_and_there_is_no_module_map`, `tests/test_lucy_core_cards.py`, `tests/test_lucy_agent.py` (all passing, run 2026-11-30). **Independently Verified:** No.
14. **LR-0490-14 - Delete the old path.** **Acceptance:** After the gates have held on staging, the hand-written Cloud tools and prompt are removed and `cloud_tools.py` is gone. **Implementation:** Not started. **Independently Verified:** No.

## Governance

Accepted by the owner on 2026-11-29 on the approved plan. Implementation advances only with a source and test commit that meets a task's acceptance; independent verification needs a named reviewer. ADR-0476 keeps its text and carries a dated update that points here.
