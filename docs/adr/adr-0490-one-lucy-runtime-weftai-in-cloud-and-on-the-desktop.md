# ADR-0490 - One Lucy runtime: WeftAI in Cloud and on the desktop

- **Decision:** Accepted (owner, 2026-11-29; the owner approved the plan).
- **Implementation:** 0/14 Implemented; 1/14 In progress; 13/14 Not started.
- **Independent verification:** 0/14 Verified.
- **Programme/date/baseline:** Lucy one runtime (LR); 2026-11-29; branch `feat/lucy-one-runtime`, pull request #187, merged from main at `a22bd7ff`.
- **Priority / phase:** P1 / phase 1 of 14 started. **Owner:** Unassigned. **Implementing PR/SHA:** #187 (`799584ce` is the first piece).
- **Existing ADR owners:** ADR-0476 (Lucy in Cloud), ADR-0311 to ADR-0313 and ADR-0335 (local Lucy's run, registry and tests), ADR-0404 (the Lucy AI gateway), ADR-0481 and ADR-0484 (the allowance and the meter), ADR-0488 (room social features). Their decisions stay as written; the update notes in ADR-0476 and below say how this record changes one row.
- **Source touchpoints:** `src/selecta/lucy/core/` (new), `src/selecta/lucy/tools.py`, `tools_ops.py`, `proposal_ops.py`, `scope_ops.py`, `policy.py`, `agent.py`, `cloud_agent.py`, `cloud_tools.py`, `cloud_prompt.py`, `cloud_world.py`, `tools/lucy_eval.py`, `tests/lucy_eval/`.
- **Flag:** `lucy.cloud_plans` (to be added to `src/selecta/flags/lucy.json` in task 4; cloud mode only). Off: Cloud Lucy keeps its plain named tools, exactly as today.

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

## Implementation checklist - 0/14 Implemented; 1/14 In progress; 0/14 independently Verified

1. **LR-0490-01 - Core bundle.** **Acceptance:** One bundle per profile in `src/selecta/lucy/core/`, with no process-wide state and operations reading through a data port. **Implementation:** In progress; `bundle.py`, `port.py`, `cards.py` and `abort.py` exist (`799584ce`); no profile is built on them yet. **Independently Verified:** No.
2. **LR-0490-02 - Cloud operations.** **Acceptance:** `tracks.search` and the standard operations, `mix.current`, `mixes.list`, `proposals.new` and `proposals.change` over the Cloud data port; a fresh runtime and result store per turn; empty and one-song references refused; idempotent within a turn. **Implementation:** Not started. **Independently Verified:** No.
3. **LR-0490-03 - Evaluation aliases and metrics.** **Acceptance:** `tools/lucy_eval.py` records the gate numbers (passes, cost, invalid first plans, model calls per case, duplicate proposals) for both paths. **Implementation:** Not started. **Independently Verified:** No.
4. **LR-0490-04 - Split `cloud_agent.py` and add the flag.** **Acceptance:** The Cloud run loop is split so the tool path is one choice; `lucy.cloud_plans` is in `src/selecta/flags/lucy.json` and, off, the app behaves as before. **Implementation:** Not started. **Independently Verified:** No.
5. **LR-0490-05 - The plan path.** **Acceptance:** With the flag on, a Cloud turn binds the one WeftAI tool in the loose dialect and runs plans; cost is checked before each model call. **Implementation:** Not started. **Independently Verified:** No.
6. **LR-0490-06 - Facts operations and generated lists.** **Acceptance:** `plans.list` and `account.me` answer from the product's own sources; the prompt's facts and "what Lucy can see" are generated, with a test that fails if one is typed by hand. **Implementation:** Not started. **Independently Verified:** No.
7. **LR-0490-07 - Built-in planner.** **Acceptance:** An account past its allowance gets a plain answer and a rule-based proposal with no model call and no cost. **Implementation:** Not started. **Independently Verified:** No.
8. **LR-0490-08 - The evaluation run.** **Acceptance:** The 72 cases run on Free, Standard and Premium and meet the gates, or Free is moved to the generated small named tools. **Implementation:** Not started. **Independently Verified:** No.
9. **LR-0490-09 - Staff trace.** **Acceptance:** Staff can see, for one turn, the plan the model wrote, each step's result and the cost, without the person's words reaching logs. **Implementation:** Not started. **Independently Verified:** No.
10. **LR-0490-10 - Venue operations.** **Acceptance:** A venue profile bundle with its own operations and tiers, sharing nothing with Cloud's. **Implementation:** Not started. **Independently Verified:** No.
11. **LR-0490-11 - Room requests as data.** **Acceptance:** Room requests (ADR-0488) are readable by Lucy as data through an operation, and never as instructions. **Implementation:** Not started. **Independently Verified:** No.
12. **LR-0490-12 - Contract tests.** **Acceptance:** Each operation's schema, caps, field errors and reference mismatch are tested, and the tier audit runs for every bundle (this also closes the gap noted in LU-335-01). **Implementation:** Not started. **Independently Verified:** No.
13. **LR-0490-13 - Local Lucy onto the core.** **Acceptance:** `tools.py` builds its registry from a local bundle and keeps no module-level tier table or runtime; `tests/test_lucy_agent.py` still passes. **Implementation:** Not started. **Independently Verified:** No.
14. **LR-0490-14 - Delete the old path.** **Acceptance:** After the gates have held on staging, the hand-written Cloud tools and prompt are removed and `cloud_tools.py` is gone. **Implementation:** Not started. **Independently Verified:** No.

## Governance

Accepted by the owner on 2026-11-29 on the approved plan. Implementation advances only with a source and test commit that meets a task's acceptance; independent verification needs a named reviewer. ADR-0476 keeps its text and carries a dated update that points here.
