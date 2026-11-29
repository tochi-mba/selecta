# ADR-0313 - WeftAI sessions, parallel plans, rerun, caching and progress hooks

- **Decision:** Accepted (owner approval recorded 2026-11-08). The original wording "docs only, implementation pending" was true on that date; the implementation line says where it stands.
- **Implementation:** 5/8 Implemented; 1/8 In progress; 2/8 Not started (recounted against the code on 2026-11-29; it read 8/8 Not started after the code had landed in PR #39).
- **Independent verification:** 0/8 Verified.
- **Programme/date/baseline:** Lucy agentic Make a Mix (LU); 2026-11-08; main `1b53debedc3d6ef3c8d0cf6302b561b0003e8d78`.
- **Priority / phase:** P0 / WeftAI. **Owner:** Unassigned. **Implementing PR/SHA:** PR #39 (`8d1c45e7`, `c21216ae`, `430be60a`).
- **Existing ADR owners:** ADR-0052, ADR-0095, ADR-0236, ADR-0237, ADR-0297; unchanged.
- **Source touchpoints:** `src/selecta/api.py`; `src/selecta/routes/helpers.py`; `src/selecta/db.py`.

## Context and evidence boundary

WeftAI's default session is 'default'; in-memory results expire and plan histories are bounded. Cross-turn Lucy needs explicit per-conversation sessions, safe rehydration and event hooks without confusing plan reruns with saved proposal revisions. This accepted decision adds Lucy requirements; it does not assert existing capability absence or certify source implementation. Re-check source at implementation SHA.

## Proposed decision

Derive scoped session IDs; configure limits, explicit operation allowlists, typed result caches and source version checks. Use hooks for start/completion/error and handler-level progress for long jobs. Treat rerun as plan repair only, never user approval or a mutation replay.

## UI/UX and evidence contract

Each real operation maps to one tool card with progress and retry identity; expired results produce requery/recovery rather than guessed data.

**Required negative cases:** Result eviction, stale library snapshot, same step ID reuse, invalid ordinal, cancelled dependency, failed write, concurrent reads, expired plan store and restart across turns.

## Alternatives, dependencies and trade-offs

Reuse Selecta's authoritative song/mix/worker state and the documented WeftAI Python runtime rather than duplicating DJ logic in a model or new agent server. No fake progress, unconsented remote-media upload or automatic playback. Existing ADRs named above retain scope and historical status.

## Implementation checklist - 5/8 Implemented; 1/8 In progress; 2/8 Not started; 0/8 independently Verified

Update 2026-11-29: the statuses below were recounted against the code on branch `feat/lucy-one-runtime` (local Lucy's WeftAI registry, runtime, hooks and agent loop in `src/selecta/lucy/`). Implemented means the acceptance is met in source and the evidence is named; any required verification still missing is said in the evidence. Nothing here is independently Verified: that is a person's step.

1. **LU-313-01 - Scope all WeftAI sessions.** **Acceptance:** Every conversation and data home has isolated result/plan namespace. **Required verification:** Cross-conversation reference rejection tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `tools.session_id` joins a hash of the data home with the conversation id, and `agent._run` passes it as the runtime session id, so each conversation on each data home has its own result and plan namespace. Not yet done: a cross-conversation reference rejection test.
2. **LU-313-02 - Set explicit resource limits.** **Acceptance:** Max steps, parallel reads, step/plan timeouts and result caps are configured. **Required verification:** Timeout and overload tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `STEP_LIMITS` in `src/selecta/lucy/tools.py`: 12 steps, 60 s per step, 150 s per plan, 3 in parallel; the result store is capped at 200 results with a 30 minute TTL (`create_memory_store`); the per-message budgets are in `settings.py`. Test: the step budget in `test_cycle_and_step_budgets_are_enforced`. Not yet done: timeout and overload tests.
3. **LU-313-03 - Emit step lifecycle hooks.** **Acceptance:** before/after/error hooks produce durable, ordered activity records. **Required verification:** Hook/event mapping snapshots. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `tools._before` and `tools._after` append `step.started`, `step.completed`, `step.failed`, `step.skipped` or `step.cancelled` to the durable event log (`events.append` through `LucyCtx.emit`); `agent.run_plan` fills in steps the runtime never reported. Tests: `test_model_turns_stream_real_deltas_and_tools_update_cards` and `test_events_replay_in_order_from_any_cursor` in `tests/test_lucy_store.py`.
4. **LU-313-04 - Support measured handler progress.** **Acceptance:** Long operations send progress safely without inventing work percentages. **Required verification:** Long job fake-progress contract tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `LucyCtx.progress` emits `step.progress` with measured `done`, `total` and `unit`; `proposal_ops._guarded` reports its three stages through it, and the card shows no percentage without a total (`ProgressLine`). Test: `LX-0358-05` in `web/src/views/LucyLx.test.tsx`. Only the proposal operations report progress today; no other operation runs long enough to need it.
5. **LU-313-05 - Rehydrate expired read results.** **Acceptance:** Stable IDs and snapshot versions allow bounded requery after TTL/eviction. **Required verification:** Restart/TTL/cache invalidation tests. **Implementation:** Not started; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** -; **Evidence/reviewer:** Only the store settings exist (30 minute TTL, 200 results). Nothing re-reads an expired or evicted result with a stable id and a snapshot version, and a restart empties the in-memory store, so a later turn that cites an earlier result fails and the model has to ask again. No restart, TTL or invalidation test.
6. **LU-313-06 - Separate rerun and proposal revision.** **Acceptance:** WeftAI plan rerun cannot masquerade as revised song order or approval. **Required verification:** State boundary tests. **Implementation:** Not started; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** -; **Evidence/reviewer:** The WeftAI rerun feature (`weftai.plan.rerun`) is not used anywhere in `src/selecta/lucy/`, so a rerun cannot stand in for a revision today, but nothing states or tests the boundary. A retried turn is a whole new attempt (see LU-311-06), not a plan rerun.
7. **LU-313-07 - Guard writes on replay.** **Acceptance:** Successful writes not repeated by automatic rerun; host enforces approval and idempotency. **Required verification:** Write-rerun refusal and fault injection. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** Approval commits are idempotent and checked: `commit.py`, `test_only_the_current_revision_can_be_approved_and_commits_are_idempotent` and `test_a_crashed_commit_is_reconciled_by_looking_not_guessing` in `tests/test_lucy_api.py`; and no automatic rerun exists. Proposal writes are guarded only by the expected revision, not made idempotent within a turn, so a replayed turn can add a second revision. Open until proposal writes are idempotent and a write-rerun test exists.
8. **LU-313-08 - Test parallel dependency semantics.** **Acceptance:** Independent reads overlap; dependent steps and writes observe correct order. **Required verification:** Deterministic concurrency scheduler tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** Scheduling is WeftAI's: independent reads overlap up to `maxParallel` 3, a dependent step waits for what it references, and a write keeps its written order against every other step (`weftai/plan/validate.py` in `weftai==0.7.0`); the host sets the limit in `STEP_LIMITS`. Not yet done: a deterministic scheduler test in this repo (it lives in the WeftAI library).

## Preservation and proof

Preserve original local audio, deliberate Pause and one audio owner, real song/seam identity, current/draft scope and Undo, atomic consented bridge, Studio 8 lanes/8–64 cells, truthful Library readiness, blind study neutrality and frozen-revision FLAC. Verify relevant stale/failed/offline/race/RTL/320px/400% zoom/forced-colour/Still/audio cases. A docs-only PR is not implementation evidence.

## Programme state

Proposed → owner decision (dated); source PR+SHA → Implemented only upon task-specific proof; independent reviewer/device/audio/AT evidence → Verified. [Roadmap](selecta-lucy-roadmap.md) · [checklist](selecta-lucy-implementation-checklist.md) · [evidence](selecta-lucy-implementation-evidence.md) · [verification](selecta-lucy-verification-matrix.md) · [release](selecta-lucy-release-gates.md).
