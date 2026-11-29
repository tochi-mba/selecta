# ADR-0312 - WeftAI Python registry, typed music collections and provider adapters

- **Decision:** Accepted (owner approval recorded 2026-11-08). The original wording "docs only, implementation pending" was true on that date; the implementation line says where it stands.
- **Implementation:** 6/8 Implemented; 2/8 In progress; 0/8 Not started (recounted against the code on 2026-11-29; it read 8/8 Not started after the code had landed in PR #39).
- **Independent verification:** 0/8 Verified.
- **Programme/date/baseline:** Lucy agentic Make a Mix (LU); 2026-11-08; main `1b53debedc3d6ef3c8d0cf6302b561b0003e8d78`.
- **Priority / phase:** P0 / WeftAI. **Owner:** Unassigned. **Implementing PR/SHA:** PR #39 (`8d1c45e7`, `c21216ae`, `430be60a`).
- **Existing ADR owners:** ADR-0236, ADR-0237, ADR-0238, ADR-0269; unchanged.
- **Source touchpoints:** `pyproject.toml`; `src/selecta/analysis/song.py`; `src/selecta/routes/helpers.py`.

## Context and evidence boundary

Selecta is Python 3.12/FastAPI; a separate TypeScript agent backend is not necessary. The Python WeftAI package supports typed collections, plans, ref fields, standard operations, registry filters and provider adapters, but Lucy-specific operations are new work. This accepted decision adds Lucy requirements; it does not assert existing capability absence or certify source implementation. Re-check source at implementation SHA.

## Proposed decision

Pin a tested released WeftAI Python version and compatible provider package. Define typed Tracks, DirectedSeams, ProposalSongs and relevant value outputs with stable keys and field descriptors; use standard collection operations where fit and custom handlers for Selecta music logic.

## UI/UX and evidence contract

The model sees short labels, true match counts and bounded previews; the UI receives typed real result metadata. Internal paths and sensitive record IDs are never gratuitously exposed to provider text.

**Required negative cases:** Pydantic/schema incompatibility, unknown operation, ref type mismatch, bad 1-based ordinal, truncated intermediate result, provider schema limitations, empty collections and dependency version drift.

## Alternatives, dependencies and trade-offs

Reuse Selecta's authoritative song/mix/worker state and the documented WeftAI Python runtime rather than duplicating DJ logic in a model or new agent server. No fake progress, unconsented remote-media upload or automatic playback. Existing ADRs named above retain scope and historical status.

## Implementation checklist - 6/8 Implemented; 2/8 In progress; 0/8 Not started; 0/8 independently Verified

Update 2026-11-29: the statuses below were recounted against the code on branch `feat/lucy-one-runtime` (local Lucy's WeftAI registry, runtime, hooks and agent loop in `src/selecta/lucy/`). Implemented means the acceptance is met in source and the evidence is named; any required verification still missing is said in the evidence. Nothing here is independently Verified: that is a person's step.

1. **LU-312-01 - Pin Python WeftAI dependencies.** **Acceptance:** Version/lock/license/Windows/Python support verified at implementation SHA. **Required verification:** Clean install on Windows/Linux and packaging CI. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `weftai==0.7.0` is pinned exactly in `pyproject.toml` and locked with hashes in `uv.lock`; the wheel is MIT and needs Python 3.12 or later (its `METADATA`); CI installs with `uv sync --locked` (`.github/workflows/test.yml`, Windows runners). Not yet done: a Linux clean-install check for the desktop app and a packaging CI step.
2. **LU-312-02 - Define typed music collections.** **Acceptance:** Stable Track/Seam/Proposal collection keys and fields with provenance. **Required verification:** Schema snapshots and duplicate-identity tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `Tracks`, `Seams` and `ProposalSongs` in `src/selecta/lucy/tools.py` are typed collections with a stable key (track id, seam key, proposal-song occurrence), field descriptors and measured-only values (unknown is null). Not yet done: schema snapshot tests and duplicate-identity tests.
3. **LU-312-03 - Register standard filtering operations.** **Acceptance:** Typed filter/count/countBy/distinct/details with bounded display and honest caps. **Required verification:** WeftAI standard-operation conformance tests. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `tools.build_runtime` adds `standard_operations(...)` for all three collections (filter, count, countBy, distinct, mostCommon, first, pick, details); results are capped with an honest count (`PREVIEW`, `card_payload`). Used in `PLAN` in `tests/test_lucy_agent.py` (`tracks.filter`).
4. **LU-312-04 - Define custom Selecta operations.** **Acceptance:** Music planner/analysis handlers use existing services, never raw arbitrary model code. **Required verification:** Integration fixture against real library. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** Custom operations call Selecta's own services and never run model-written code: `src/selecta/lucy/tools_ops.py` (library, analysis, transitions, memory), `proposal_ops.py` (plan, revise, remove rule, read current) and `scope_ops.py` (read and copy a scoped mix). Tests: `tests/test_lucy_api.py` and `tests/test_lucy_ready.py` run them over a synthetic library. Not yet done: a run against a real library.
5. **LU-312-05 - Describe operation permissions.** **Acceptance:** effects read/write, destructive/idempotent/openWorld annotations match actual behaviour. **Required verification:** Registry lint and capability audit. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** `tools.define` sets `effects` and annotations from the operation's host-enforced tier (`policy.OPERATION_TIERS`), and `policy.audit` is run when the runtime is built, refusing a mismatch. Test: `test_every_offered_operation_has_a_tier_that_matches_its_effects` in `tests/test_lucy_agent.py`.
6. **LU-312-06 - Connect provider tool binding.** **Acceptance:** Selected model's schema/tool wire supports validated WeftAI plans. **Required verification:** Provider adapters contract matrix. **Implementation:** Implemented; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** `agent._run` binds one tool with WeftAI's `bind_tool` (`anthropic` dialect for Anthropic, `loose` for others) and `providers.py` carries `tool` and `results` for `AnthropicProvider`, `OpenAICompatibleProvider` and `ScriptedProvider`. Tests: `tests/test_lucy_agent.py` (scripted provider). Not yet done: a contract matrix that runs the same plan through each provider's wire format.
7. **LU-312-07 - Test reference semantics.** **Acceptance:** Typed references, sessions, 1-based full-set ordinals and invalid fields behave as documented. **Required verification:** WeftAI Python test harness. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `c21216ae`; **Evidence/reviewer:** Typed references (`$all`, `$fast`) and unknown operations are exercised by `PLAN` and `test_unknown_operations_other_tools_and_bad_plans_never_run` in `tests/test_lucy_agent.py`; sessions are scoped (see LU-313-01). Not covered in this repo: 1-based full-set ordinals and invalid field names; those are tested only inside the WeftAI library.
8. **LU-312-08 - Reconcile package/source versions.** **Acceptance:** No main-branch-only API assumed available in deployed PyPI wheel. **Required verification:** Release/version fixture and install smoke test. **Implementation:** In progress; **Independently Verified:** No; **Owner:** Unassigned; **Implementation PR/SHA:** PR #39 @ `8d1c45e7`; **Evidence/reviewer:** The code uses only what the released 0.7.0 wheel ships (the venv installs `weftai-0.7.0`), but `agent.py` imports `weftai._abort.AbortController`, a private module, with no version fixture or install smoke test guarding it. Open until one exists.

## Preservation and proof

Preserve original local audio, deliberate Pause and one audio owner, real song/seam identity, current/draft scope and Undo, atomic consented bridge, Studio 8 lanes/8–64 cells, truthful Library readiness, blind study neutrality and frozen-revision FLAC. Verify relevant stale/failed/offline/race/RTL/320px/400% zoom/forced-colour/Still/audio cases. A docs-only PR is not implementation evidence.

## Programme state

Proposed → owner decision (dated); source PR+SHA → Implemented only upon task-specific proof; independent reviewer/device/audio/AT evidence → Verified. [Roadmap](selecta-lucy-roadmap.md) · [checklist](selecta-lucy-implementation-checklist.md) · [evidence](selecta-lucy-implementation-evidence.md) · [verification](selecta-lucy-verification-matrix.md) · [release](selecta-lucy-release-gates.md).
