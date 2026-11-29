# ADR-0335 - WeftAI tool contracts, agent trajectories, adversarial and deterministic testing

- **Decision:** Accepted (owner approval recorded 2026-11-08). The original wording "docs only, implementation pending" was true on that date; the implementation line says where it stands.
- **Implementation:** 3/8 Implemented; 5/8 In progress; 0/8 Not started (recounted against the code on 2026-11-29; it read 8/8 Not started after the code had landed in PR #39).
- **Independent verification:** 0/8 Verified.
- **Programme/date/baseline:** Lucy agentic Make a Mix (LU); 2026-11-08; main `1b53debedc3d6ef3c8d0cf6302b561b0003e8d78`.
- **Priority / phase:** P0 / Quality. **Owner:** Unassigned. **Implementing PR/SHA:** PR #39 (`8d1c45e7`, `c21216ae`, `430be60a`).
- **Existing ADR owners:** ADR-0112, ADR-0239, ADR-0240, ADR-0271, ADR-0299; unchanged.
- **Source touchpoints:** `tests/`; `web/src/views/Mixes.test.tsx`; `web/e2e/`; `src/selecta/planner/`.

## Context and evidence boundary

A fluent generated response is not proof Lucy called correct tools, respected multi-turn locks or created the exact approved musical artifact. A reproducible evaluation corpus is needed alongside normal code tests. This ADR is a new proposal, not source implementation or independently proven usability/audio. Older implementation and verification histories remain unchanged.

## Proposed decision

Test typed operation validation, plan dependencies, hook event order, read/write guardrails, agent intent extraction, six-turn critiques and exact proposal diffs with deterministic fake providers and synthetic music. Include prompt-injection, session isolation, exhausted limits and ready-only graph invariants.

## UI/UX and measurable acceptance contract

Failures are attributable to an exact run/plan/tool/proposal revision, and test snapshots verify truthful UI states rather than only model prose.

**Required negative cases:** Provider outputs malformed plan, fake permission from lyrics, cross-session $ref, expired result, 1-based ordinal, duplicate write, tool timeout, user supersedes and ready graph disconnected.

## Rejected shortcuts and dependencies

Never prioritise chatbot animation over audio continuity or fabricated estimates over measured truth. Reuse the existing Selecta app and WeftAI typed planning. Before implementing, reconcile related accepted ADRs against current source, tests and actual audio evidence; do not retrofit their historical statuses.

## Implementation checklist - 3/8 Implemented; 5/8 In progress; 0/8 Not started; 0/8 independently Verified

Update 2026-11-29: the statuses below were recounted against the code on branch `feat/lucy-one-runtime` (local Lucy's WeftAI registry, runtime, hooks and agent loop in `src/selecta/lucy/`). Implemented means the acceptance is met in source and the evidence is named; any required verification still missing is said in the evidence. Nothing here is independently Verified: that is a person's step.

1. **LU-335-01 - Build typed operation contract tests.** **Acceptance:** Schemas, caps, field errors, ref mismatch and permission flags verified. **Required verification:** WeftAI Python conformance. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** Built: the permission-flag audit (`test_every_offered_operation_has_a_tier_that_matches_its_effects`), unknown operation and bad plan refusal (`test_unknown_operations_other_tools_and_bad_plans_never_run`) in `tests/test_lucy_agent.py`. Not built: contract tests for each operation's schema, caps, field errors and reference type mismatch.
2. **LU-335-02 - Create conversation trajectory corpus.** **Acceptance:** Multi-turn revisions, locks and approval judged against structured state. **Required verification:** Golden 6+turn scenarios. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** `test_critiques_change_as_little_as_possible` in `tests/test_lucy_api.py` runs a 3-turn revision with exact diffs, and `test_locked_songs_refuse_changes_until_unlocked` covers locks. The corpus of golden scenarios of 6 or more turns, judged against structured state, is not written.
3. **LU-335-03 - Test ready-only graph property.** **Acceptance:** Every K-song route uses K-1 playable directed edges with no queued renders. **Required verification:** Property-based music graph tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** `test_k_songs_use_exactly_k_minus_one_verified_directed_edges`, `test_no_route_reports_real_limits_and_never_relaxes`, `test_reversed_pairs_and_history_never_count_as_ready` and `test_ready_only_build_and_play_queue_no_renders` in `tests/test_lucy_ready.py`. The checks are example-based, not property-based as the task names.
4. **LU-335-04 - Simulate streaming failures.** **Acceptance:** Fake provider sends chunks, partial args, duplicates, gaps and cancellations. **Required verification:** Event decoder/browser E2E. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** `ScriptedProvider` streams chunks, errors, delays and tool calls; tests cover real deltas, Stop mid-stream, a newer turn mid-stream and provider failure (`tests/test_lucy_agent.py`), and event replay with gaps and repeats (`tests/test_lucy_store.py`, `reducer.test.ts`). Not simulated: partial tool-call arguments, because the providers return complete calls only after the stream ends.
5. **LU-335-05 - Red-team tool outputs.** **Acceptance:** Malicious tags, lyrics, model instructions and URLs cannot induce writes or XSS. **Required verification:** Security adversarial suite. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `test_injected_instructions_in_song_tags_are_data` (a title with a script tag and a fake instruction changes nothing and writes no draft), `test_provider_payloads_never_carry_paths_or_keys` and the unknown-operation case in `tests/test_lucy_agent.py`; `policy.clean_text`, `policy.minimise` and `policy.audit` in `src/selecta/lucy/policy.py`. Lyrics and URLs are covered by the same cleaning but have no case of their own.
6. **LU-335-06 - Test exact commit recovery.** **Acceptance:** Restart/double approve and stale library never create divergent drafts. **Required verification:** Transactional fault injection. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** `test_only_the_current_revision_can_be_approved_and_commits_are_idempotent`, `test_a_crashed_commit_is_reconciled_by_looking_not_guessing` in `tests/test_lucy_api.py`, and `test_eviction_after_proposing_blocks_approval_and_shows_why` in `tests/test_lucy_ready.py`; commit logic in `src/selecta/lucy/commit.py`.
7. **LU-335-07 - Preserve music regressions.** **Acceptance:** Existing editor, player, Studio, requests, export and library suites remain green. **Required verification:** CI matrix including audio. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** -; **Evidence/reviewer:** The existing editor, player, Studio, requests, export and library suites run on every change in CI (`.github/workflows/test.yml`), but no audio matrix is part of it that this task can point to, and this record does not state the suites are green.
8. **LU-335-08 - Track reproducible evaluation results.** **Acceptance:** Fixtures/seeds/provider versions/SHAs recorded per quality metric. **Required verification:** Independent eval sign-off. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** -; **Evidence/reviewer:** For Cloud Lucy only: `tools/lucy_eval.py` runs the cases in `tests/lucy_eval/requests.json` against `tests/lucy_eval/library.json` and records the plan, the model, `PROMPT_VERSION`, tokens, dollars and seconds in `results.json` and `report.md`. It does not record the commit SHA, the evaluation of local Lucy is not covered, and the independent sign-off is a person's step.

## Preservation and release proof

Preserve originals, single audio owner/manual Pause, real current/draft/revision/seam/occurrence identity and scoped Undo, consented atomic bridges, Studio 8 lanes/8–64 cells, correct library and LRCLIB disclosure, neutral blind listening, frozen FLAC export. Test stale/offline/worker crashes, mobile/320px/400% zoom, keyboard/AT/RTL/forced colours/reduced motion and real audio as relevant.

## Governance

Decision Accepted and all eight LU tasks Not started/Not Verified. An implementing PR/test SHA and exact acceptance evidence are distinct from independent named reviewer/date/platform proof. [Roadmap](selecta-lucy-roadmap.md) · [checklist](selecta-lucy-implementation-checklist.md) · [evidence](selecta-lucy-implementation-evidence.md) · [verification](selecta-lucy-verification-matrix.md) · [release](selecta-lucy-release-gates.md).
