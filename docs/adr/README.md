# Current task status of every programme

Recounted from each checklist's own task lines by `src/selecta/audit/checklist_summary.py`; `tests/test_checklist_summary.py` fails when this table is stale. Status lines further down are dated snapshots.

<!-- checklist-summary:start (written by checklist_summary.py --write) -->
| Programme | Tasks | Implemented | In progress | Not started | Needs a person | Superseded | Ticked | Independently Verified |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Selecta 2.0 (T)](implementation-checklist.md) | 279 | 253 | 0 | 1 | 24 | 1 | 251 | 0 |
| [UI/UX polish (P)](polish-implementation-checklist.md) | 143 | 120 | 1 | 1 | 20 | 1 | 114 | 0 |
| [Selecta 3.0 (S3)](selecta-3-implementation-checklist.md) | 258 | 231 | 0 | 0 | 27 | 0 | 224 | 0 |
| [Selecta 3.1 (S31)](selecta-3-1-implementation-checklist.md) | 116 | 96 | 1 | 0 | 19 | 0 | 0 | 0 |
| [Selecta 4.0 (S4)](selecta-4-implementation-checklist.md) | 250 | 231 | 17 | 2 | 0 | 0 | 71 | 0 |
| [Experience-first (EX)](selecta-experience-implementation-checklist.md) | 105 | 102 | 0 | 0 | 0 | 3 | 59 | 51 |
| [Microinteraction (MI)](selecta-microinteraction-implementation-checklist.md) | 240 | 213 | 27 | 0 | 0 | 0 | 213 | 0 |
| [Creative interface (CI)](selecta-creative-interface-implementation-checklist.md) | 140 | 108 | 1 | 0 | 31 | 0 | 108 | 0 |
| [Flow (SF)](selecta-flow-implementation-checklist.md) | 400 | 267 | 15 | 68 | 46 | 4 | 263 | 0 |
| [Gap polish (GP)](selecta-gap-polish-implementation-checklist.md) | 128 | 111 | 0 | 0 | 17 | 0 | 111 | 0 |
| [Final polish (FP)](selecta-final-polish-implementation-checklist.md) | 64 | 53 | 11 | 0 | 0 | 0 | 0 | 0 |
| [Measured micro-polish (MP)](selecta-measured-micro-polish-implementation-checklist.md) | 224 | 194 | 29 | 1 | 0 | 0 | 194 | 0 |
| [Library + Lucy (LX)](selecta-library-lucy-experience-implementation-checklist.md) | 208 | 179 | 29 | 0 | 0 | 0 | 147 | 0 |
| [Unified finish (UF)](selecta-unified-finish-implementation-checklist.md) | 192 | 192 | 0 | 0 | 0 | 0 | 123 | 0 |
| [Selecta Cloud (SC)](selecta-cloud-implementation-checklist.md) | 136 | 93 | 38 | 5 | 0 | 0 | 91 | 0 |
| [selecta-autopilot-implementation-checklist.md](selecta-autopilot-implementation-checklist.md) | 120 | 14 | 1 | 105 | 0 | 0 | 0 | 0 |
| [selecta-business-implementation-checklist.md](selecta-business-implementation-checklist.md) | 179 | 23 | 1 | 155 | 0 | 0 | 0 | 0 |
| [selecta-lucy-usage-implementation-checklist.md](selecta-lucy-usage-implementation-checklist.md) | 52 | 4 | 41 | 7 | 0 | 0 | 4 | 0 |
| [selecta-service-operations-implementation-checklist.md](selecta-service-operations-implementation-checklist.md) | 30 | 0 | 4 | 26 | 0 | 0 | 0 | 0 |
<!-- checklist-summary:end -->

---

# SelectaDJ - Desktop and Cloud Lucy's tables (2026-12-06)

**Proposed:** [ADR-0491](adr-0491-desktop-and-cloud-lucy-keep-their-own-conversation-tables.md), from the to-do clear (T-20261126-83c2). Desktop Lucy's tables stay in the person's library and Cloud Lucy's in the multi-tenant database: their conversations, turns, messages and events are close cousins but their proposals are different models of saving, so the record shares code (`lucy.core`), not tables, and copies no conversation. Nothing to build.

---

# SelectaDJ - One Lucy runtime (2026-11-29)

**Accepted by the owner on 2026-11-29:** [ADR-0490](adr-0490-one-lucy-runtime-weftai-in-cloud-and-on-the-desktop.md), programme prefix LR, branch `feat/lucy-one-runtime` (pull request #187), behind `lucy.cloud_plans`. Both assistants called Lucy, the desktop one and the Cloud one, run on WeftAI through one registry bundle per profile, so product facts and tools are generated from code and cannot drift apart. The record says a tier is switched on only when the evaluation gates hold; on 2026-11-29 the owner switched the plan path on for every plan on a part evaluation (the model calls gate was not met), so `lucy.cloud_plans` is on by default and the plain Cloud tools stay as the way back for one release. It changes one row of [ADR-0476](adr-0476-lucy-in-cloud.md), which carries a dated note. 7 of 14 tasks implemented and 1 in progress (the evaluation, run partly); 0 independently Verified.

---

# SelectaDJ - Uploading songs from this device (2026-11-26)

**Proposed; the owner made its decisions on 2026-11-26:** [ADR-0489](adr-0489-uploading-songs-from-this-device-to-the-cloud-library.md), phase 6 of the plan "Cloud with music in two places", behind `cloud.move_to_cloud`. A member with the cloud library grant can upload songs from this device to the cloud library, after one sheet that says what the batch would do and, once per wording, a short rights statement. The upload joins the same song, the file on the device is never touched, the song plays from the cloud library only after the upload is verified (or from both, by choice), and "Play from this device again" undoes it. Accounts without the grant see nothing new. It narrows ADR-0455, 0457, 0458 and 0465. 3 of 7 tasks implemented and 4 in progress; 0 independently Verified.

---

# Selecta Room Social ADR (2026-11-25)

**Proposed; the owner approved the build plan on 2026-11-25:** [ADR-0488](adr-0488-room-social-features.md), programme prefix RS. Five things a room can do together, in party rooms and venue rooms: pick the next song, keep the songs you liked, reactions that teach the DJ, dedications from a fixed list, and tonight in numbers. Phones send only taps, votes and picks from a list (ADR-0416's no-free-text rule holds), and every feature works with phones alone; a paired screen only adds a shared view. 1 of 12 tasks implemented and 11 in progress (built and tested on the server, not yet walked in a browser); 0 independently Verified. Baseline main `ae460274`.

---

# Selecta Lucy Usage ADR set (2026-11-25)

**Accepted by the owner on 2026-11-25, building on ADR-0402, ADR-0404, ADR-0464 and ADR-0476:** 8 ADRs, [ADR-0480](adr-0480-lucy-usage-goal-evidence-and-boundaries.md) to [ADR-0487](adr-0487-lucy-usage-measurement-migration-and-rollout.md), programme prefix LM, baseline `main` at `f5b6a4a`. They replace Lucy's turns per class per calendar month, and the hidden monthly dollar ceiling beneath them, with one cost-weighted allowance on a rolling five-hour session under a weekly limit, shown by one meter that reads what the gateway enforces. Prices and the 40% rule are unchanged, every size is a hypothesis until beta costs are measured, and it is being built behind flags that are off for everyone: 52 tasks in the [Lucy Usage checklist](selecta-lucy-usage-implementation-checklist.md), research in [docs/research/ai-chat-usage-limits.md](../research/ai-chat-usage-limits.md).

**Start here:** [goal and the five faults found (0480)](adr-0480-lucy-usage-goal-evidence-and-boundaries.md), [one cost-weighted allowance (0481)](adr-0481-one-cost-weighted-lucy-allowance.md), [session window and weekly limit (0482)](adr-0482-rolling-session-window-and-weekly-limit.md), [behaviour at the limit (0483)](adr-0483-behaviour-at-the-limit-and-truthful-words.md), [the meter (0484)](adr-0484-one-truthful-lucy-usage-meter.md), [plan multipliers (0485)](adr-0485-plan-multipliers-and-one-allowance-catalogue.md), [extra usage credits, deferred (0486)](adr-0486-extra-usage-credits.md), [measurement and rollout (0487)](adr-0487-lucy-usage-measurement-migration-and-rollout.md).

---

# SelectaDJ - One brain, two studios (2026-11-25)

**Proposed; the plan it records was approved by the owner on 2026-11-25:** [ADR-0479](adr-0479-one-brain-two-studios.md), programme prefix OB, baseline `main` at `f5b6a4ab`. One Python planner for Desktop and Cloud, one storage layer both run on, and two studios (SelectaDJ's workers, the member's browser) that render the same transition scripts. It narrows or amends ADR-0391, 0393, 0394, 0405, 0418, 0455, 0456, 0457, 0459, 0465 and 0469, and says exactly how in its own table. Words: [glossary](../engineering/glossary.md). Research: [transition craft, part two](../research/transition-craft-2.md), [the device studio](../research/browser-studio.md).

---

# SelectaDJ - Browser-first Cloud ADR set (2026-11-17)

**Strictly additive docs-only set, accepted by the owner on 2026-11-17:** 13 ADRs, [ADR-0455](adr-0455-browser-first-cloud-goal-and-two-cloud-modes.md) to [ADR-0467](adr-0467-rollout-order-refactor-sequence-and-governance.md), programme prefix BF, baseline `main` at `7d7f7932`, joined on 2026-11-18 by [ADR-0468](adr-0468-one-shell-and-design-system-consolidation.md) (one shell for hosted Cloud behind `cloud.hosted_shell` and the UI/UX overhaul's design-system consolidation; entry page [docs/engineering/design-system.md](../engineering/design-system.md)) and [ADR-0469](adr-0469-one-song-one-fingerprint.md) (per-workspace device storage, fingerprint-keyed derived-data reuse behind `cloud.content_cache`, and the cross-tenant sharing rules). The local-first personal Cloud becomes the default Cloud experience: the browser owns audio (import, playback, DSP, render, export) and Cloud holds metadata, portable recipes, Rooms, billing and signed commands, receiving audio only from hosted-flag accounts. The existing hosted media plane is kept, admin-granted per account behind a new `cloud.hosted_media` flag (gating new uploads and processing only; stored media stays playable); every account that ever uploaded is grandfathered before the default flips; nothing is retired, deleted or repriced. Phones remote-control a playing browser device with signed, fenced, TTL-limited metadata commands. Standalone local SelectaDJ is unchanged. All ADR decisions Accepted; of the 126 BF tasks (95 in ADR-0455 to ADR-0467, 12 in ADR-0468, 19 in ADR-0469), 90 Implemented, 25 In progress, 9 Not started and 2 recorded follow-ups (recounted from each ADR's Implementation header on PR #96, 2026-11-19); 0 independently Verified; checklists are inline in the ADRs (no separate checklist file, so this programme does not appear in the table above). ADR numbers 0455 to 0485 used on the abandoned, never-merged PR #64 branch are superseded by this set.

# Selecta Service Operations ADR set (2026-11-20)

**Proposed follow-on to ADR-0410:** [ADR-0470](adr-0470-live-dependency-health-and-readiness.md) to [ADR-0474](adr-0474-monitoring-plane-security-reliability-and-release-gates.md), programme prefix OP. These ADRs turn the existing admin health placeholders into a complete contract for live dependency probes, provider quotas and cost guardrails, incident routing, a truthful operator overview and an independently survivable monitoring plane. They cover Render, Postgres, Cloudflare R2, Modal, WorkOS, Stripe, Anthropic, Resend, Grafana and Sentry. No provider monitoring is claimed complete merely because a UI row or mock fixture exists. Track all 30 tasks in the [Service Operations implementation checklist](selecta-service-operations-implementation-checklist.md).

**Proposed, building on ADR-0415 and ADR-0461:** [ADR-0475](adr-0475-every-device-a-controller.md), every signed-in device a controller: a device that is not the speaker steers it and sees what each device can play.

**Proposed, building on ADR-0404 and ADR-0311:** [ADR-0476](adr-0476-lucy-in-cloud.md), Lucy in Cloud: the full conversation over the catalogue and recipes, every turn through the AI gateway.

**Start here:** [goal and two Cloud modes (0455)](adr-0455-browser-first-cloud-goal-and-two-cloud-modes.md), [hosted-media gating (0456)](adr-0456-hosted-media-mode-preservation-and-flag-gating.md), [remote-control fencing (0461)](adr-0461-remote-control-protocol-commands-fencing-takeover.md), [release gates (0466)](adr-0466-release-gates-tests-and-independent-verification.md), [one shell and the design system (0468)](adr-0468-one-shell-and-design-system-consolidation.md).

---

# SelectaDJ for Business (2026-11-12)

**Proposed programme, prefix BZ:** [ADR-0441](adr-0441-business-goal-boundary-and-pricing.md) (goal, product boundary and per-venue pricing) to [ADR-0454](adr-0454-business-edge-cases-stress-and-release-gates.md) (edge cases, stress and the two release gates), chapter [docs/saas/19-business-venues.md](../saas/19-business-venues.md). Venues pay per venue for unattended, automatically mixed music from their own library; nothing is sold until the owner turns `business.signups` on after Gate S (docs/verification/bz-gate-register.md) and a signed GO record. Individual Free, Standard and Premium plans, local SelectaDJ and every personal guarantee are unchanged; the business plan entry sits beside the individual catalogue, never inside it. Each ADR's header carries its own implementation count; 0 independently Verified.

---

# Selecta - proposed Autopilot and full-product UX integration (2026-11-12)

**Strictly additive docs-only proposal:** [24 ADRs, ADR-0417–0440](selecta-autopilot-roadmap.md), [120 implementation checklist items](selecta-autopilot-implementation-checklist.md), [feature-preservation map](selecta-autopilot-feature-parity.md), [evidence ledger](selecta-autopilot-implementation-evidence.md), [release gates](selecta-autopilot-release-gates.md). All new ADRs Proposed, all new tasks Not started, 0 Independently Verified. Existing functionality, code, audio, historic ADRs and previous project statuses remain unchanged. No existing feature is authorized for removal.

---


# Selecta - Selecta Cloud (SaaS) proposal (2026-11-09)

**26 accepted ADRs, [ADR-0391](adr-0391-selecta-cloud-goal-and-local-guarantees.md) to [ADR-0416](adr-0416-rooms-guest-requests.md):** a subscription cloud edition beside the local app, from one codebase. Free, Standard and Premium plans (10, 50 and 100 GB); a durable job queue in Postgres with per-account fair shares by tier, leases and fencing; workers that scale by adding containers; R2 storage with server-completed uploads; Stripe billing; Lucy routed to hosted models per tier; staff roles and an admin console; one playing device per account; Premium Rooms with QR-code guest requests; and layered feature-flag targeting on top of [ADR-0390](adr-0390-feature-flags.md). All 26 Accepted by the owner on 2026-11-09; implementation tracked in the [checklist](selecta-cloud-implementation-checklist.md); 0 independently Verified. Baseline main `3c2f1eb`.

**Scope:** Desktop (local mode) keeps every guarantee in earlier ADRs, including ADR-0025 and ADR-0072, and its flags behave exactly as ADR-0390 describes; ADR-0391 scopes the earlier SaaS non-goals to local mode without changing any older status. The [guarantees in each place](../saas/README.md#guarantees-in-each-place) are the concise contract for Desktop and Cloud.

**Start here:** [Proposal](../saas/README.md) · [Queue and scheduling](../saas/04-queue-and-scheduling.md) · [Devices and Rooms](../saas/11a-devices-and-rooms.md) · [Feature flags](../saas/11b-feature-flags.md) · [Roadmap and risks](../saas/17-roadmap-and-risks.md) · [Licence register](../saas/licence-register.md)

---

# Selecta - Feature flags ADR proposal (2026-11-09)

**One proposed ADR, [ADR-0390](adr-0390-feature-flags.md):** a single feature-flag registry for every feature, read by the server, the site, the CLI and the tests, with a browser sweep that checks every page with each feature turned off. 7 of 8 tasks Implemented, 1 In progress, 0 independently Verified. The catalog is [docs/flags.md](../flags.md).

---

# Selecta - Unified Experience Finish ADR proposal (2026-11-08)

**Unified experience finishing programme (status at creation, 2026-11-08; current counts are in the table at the top):** 24 **Accepted** ADRs (0366–0389); **192 UF acceptance items**: 184 Not started, 8 In progress, 0 Implemented and **0 independently Verified**. Requester accepted all UF decisions on 2026-11-08; PR #41 now contains app code and tests. Implementation owners and independent reviewers remain unassigned. Baseline main `f17944530d54203e49baebdabc08a57ee9f40526`.

**Scope:** one source-verified finishing sequence, not a competing redesign: baseline research and parity → semantic CSS, primitives and async state → navigation and playback → Listen/visualisers → Make a Mix/Library/Lucy integration → drafts, Editor, Seam Inspector and Stem Studio → Requests, Discovery, Workspace and Export → responsive/accessibility → independent visual, human, performance and real-audio release gates. This PR changes **only `docs/adr/` markdown/JSON**, not application source/tests/audio or older ADR historical statuses.

**Authority:** SF/GP/FP/MP visual components and metrics retain existing ownership; LU owns Lucy agent/ready-only correctness; LX owns detailed Library/Make a Mix/Lucy redesign. UF adds cross-screen integration and verification requirements, never claims source-present features are missing simply because proposed task counters start at zero.

**Start here:** [Roadmap](selecta-unified-finish-roadmap.md) · [192-task checklist](selecta-unified-finish-implementation-checklist.md) · [evidence ledger](selecta-unified-finish-implementation-evidence.md) · [status JSON](selecta-unified-finish-code-status.json) · [overlap/parity](selecta-unified-finish-overlap-and-parity.md) · [experience contract](selecta-unified-finish-experience-contract.md) · [verification matrix](selecta-unified-finish-verification-matrix.md) · [status reconciliation](selecta-unified-finish-status-reconciliation.md) · [release gates](selecta-unified-finish-release-gates.md)

---

# Selecta - Library + Lucy experience redesign ADR proposal (2026-11-08)

**New docs-only, scoped redesign programme (status at creation, 2026-11-08; current counts are in the table at the top):** 26 **Proposed** ADRs (0340–0365), 208 individually tracked **Not started** LX implementation tasks, 0 In progress, 0 Implemented and 0 independently Verified. All owners unassigned. Planning baseline `main` `da942863e9f57e45653cfc2fda35fe463477b8be`.

**Scope:** Full visual/interaction freedom **only** for Library / Song Details and the Make a Mix front door / Lucy conversation, proposals and approval. Existing application code, tests, audio engine, older ADR statuses and unrelated routes are unchanged. The proposed redesign is **not** claimed implemented or measured.

**Start here:** [Roadmap](selecta-library-lucy-experience-roadmap.md) · [208-task checklist](selecta-library-lucy-experience-implementation-checklist.md) · [evidence ledger](selecta-library-lucy-experience-implementation-evidence.md) · [status JSON](selecta-library-lucy-experience-code-status.json) · [overlap/parity](selecta-library-lucy-experience-overlap-and-parity.md) · [interaction contract](selecta-library-lucy-experience-interaction-contract.md) · [verification](selecta-library-lucy-experience-verification-matrix.md) · [status reconciliation](selecta-library-lucy-experience-status-reconciliation.md) · [release gates](selecta-library-lucy-experience-release-gates.md)

---

# Selecta - proposed measured UI/UX micro-polish ADRs (2026-11-08)

**New documentation-only programme:** [28 ADR roadmap](selecta-measured-micro-polish-roadmap.md) · [224 implementation tasks](selecta-measured-micro-polish-implementation-checklist.md) · [per-task evidence](selecta-measured-micro-polish-implementation-evidence.md) · [status JSON](selecta-measured-micro-polish-code-status.json) · [overlap](selecta-measured-micro-polish-overlap-and-parity.md) · [geometry](selecta-measured-micro-polish-geometry-contract.md) · [verification](selecta-measured-micro-polish-verification-matrix.md) · [reconciliation](selecta-measured-micro-polish-status-reconciliation.md) · [release](selecta-measured-micro-polish-release-gates.md).

**Status at creation (2026-11-08; current counts are in the table at the top):** 28 Proposed decisions, 224 Not started acceptance items, 0 In progress, 0 Implemented, 0 independently Verified. All owners unassigned. Baseline `100df404` on 2026-11-08. No application source, tests, audio or older programme status changed.

Scope: down-to-the-pixel polish of all routes, shared components, titles, margins, alignments, player, editor, Studio, Requests, Library, Discover, Workspace, Export, overlays, motion and responsive/AT/real-audio acceptance. Existing capabilities are credited and old ADR owners retain authority.

---

# Selecta - final-polish incremental UI/UX ADRs (2026-11-08)

**Documentation-only proposal:** [Roadmap](selecta-final-polish-roadmap.md) · [Checklist](selecta-final-polish-implementation-checklist.md) · [Evidence](selecta-final-polish-implementation-evidence.md) · [JSON](selecta-final-polish-code-status.json) · [Parity](selecta-final-polish-overlap-and-parity.md) · [Verification](selecta-final-polish-verification-matrix.md) · [Reconciliation](selecta-final-polish-status-reconciliation.md) · [Release](selecta-final-polish-release-gates.md)

**Status at creation (2026-11-08; current counts are in the table at the top):** 8 ADRs (0264–0271) Proposed / owner review pending; 64 FP tasks Not started, 0 In progress, 0 Implemented and 0 independently Verified. Baseline main `5347e7309c5ff8b2e2965c2194bf2089b6ad2721`. No app source, tests, previous programme ledger, media or other functionality is modified by this proposal.

**Scope:** additive acceptance for light-mode functional boundaries, manual theme/browser chrome, live music-graphics theme parity, contextual Library selection controls, Explore information density, route-state action tiering, stacked viewport/overlay occlusion and matched Light/Dark visual evidence. Already-source-present capabilities are **not** missing features; reconcile each FP item against SF and GP requirements before any implementation.

---

# Selecta - new proposed gap-focused UI/UX polish ADRs (2026-11-08)

**Docs-only proposal:** [16 ADR roadmap](selecta-gap-polish-roadmap.md) · [128 implementation tasks](selecta-gap-polish-implementation-checklist.md) · [per-task evidence ledger](selecta-gap-polish-implementation-evidence.md) · [machine-readable status](selecta-gap-polish-code-status.json) · [whole-product overlap/parity](selecta-gap-polish-overlap-and-parity.md) · [independent verification](selecta-gap-polish-verification-matrix.md) · [historic status reconciliation](selecta-gap-polish-status-reconciliation.md) · [NO-GO gates](selecta-gap-polish-release-gates.md).

**Statuses at creation (2026-11-08; current counts are in the table at the top):** 16 Proposed decisions (owner review pending); 128 tasks Not started; 0 In progress; 0 Implemented; 0 independently Verified. Baseline `2956bc47fd735339e7216e03d27817fb3a31e92b`. No source implementation, old programme ledger, audio file or production test is modified.

The additions concern adaptive titles, Listen and Editor visual priority, music-aware search, re-linking, local backups, audio output interruptions, returning work, help, long-session fatigue, safe batch operations, mix-choice predictions, Discovery handoff, Studio comprehension, request uncertainty and Workspace troubleshooting. Existing SF ADR owners retain first-run, all fifteen visualizers, frozen-revision FLAC, baseline WCAG and audio/player safety.

---

# Selecta / Flow - owner-accepted artistic UI/UX programme (2026-11-08)

**Owner-accepted design programme (status at creation, 2026-11-08; current counts are in the table at the top):** **50 Accepted decisions, ADR-0198–0247; 400 SF implementation tasks Not started; 0 In progress, 0 Implemented and 0 independently Verified.** The new programme builds on the source as of main `c3715b14a70a0a9005e9fbc08d44576f3eac3c15` and does **not** mark existing source capabilities missing, revise old implementation histories or change any application code.

**Start here:** [50-ADR roadmap](selecta-flow-roadmap.md) · [400-task checklist](selecta-flow-implementation-checklist.md) · [per-task status and independent evidence ledger](selecta-flow-implementation-evidence.md) · [machine-readable statuses](selecta-flow-code-status.json) · [art direction and screen contracts](selecta-flow-design-contracts.md) · [feature preservation](selecta-flow-feature-parity.md) · [motion and interaction matrix](selecta-flow-interaction-matrix.md) · [source map](selecta-flow-source-map.md) · [verification matrix](selecta-flow-verification-matrix.md) · [historical status reconciliation](selecta-flow-status-reconciliation.md) · [independent NO-GO gates](selecta-flow-release-gates.md).

**Direction:** Music is art: cinematic Listen, expressive Explore and precise tactile Create; real handoff choreography and truthful musical visuals. Preserve one audio owner/manual Pause, original local media, current/draft revision and Undo, consented atomic request bridges, full eight-lane Studio, honest Library status and exact frozen-revision FLAC. The fifteen currently source-present spectrum styles remain preserved; new visualizer work concerns polish and independent acceptance, not a claim they are absent. No SaaS, accounts, subscription, cloud media, telemetry, launcher or source audio changes now.

**Status discipline:** Owner-accepted decision ≠ implementation ≠ independent verification. Previous T/P/S3/S31/S4/EX/MI/CI history remains exactly as published. This new programme's NO-GO gate applies to the **proposed redesign**, not the current app's fitness.

---

# Selecta - creative-interface synthesis ADR programme (2026-11-08): 33 accepted decisions

**Owner-accepted creative-interface programme (all 20 decisions accepted 2026-11-08; originally submitted as documentation only):** [20 ADRs, ADR-0165–0184](selecta-creative-interface-roadmap.md) · [140-task implementation checklist](selecta-creative-interface-implementation-checklist.md) · [per-task implementation and verification evidence](selecta-creative-interface-implementation-evidence.md) · [feature-parity inventory](selecta-creative-interface-feature-parity.md) · [interaction and motion matrix](selecta-creative-interface-interaction-matrix.md) · [verification matrix](selecta-creative-interface-verification-matrix.md) · [historical status reconciliation](selecta-creative-interface-status-reconciliation.md) · [NO-GO release gates](selecta-creative-interface-release-gates.md).

**CI status at creation (2026-11-08; current counts are in the table at the top):** 20 **Accepted** decisions (owner approved 2026-11-08); **140 Not started**, 0 In progress, 0 Implemented; **0 independently Verified**. Baseline: main 4c2f9f03b8b7e185a7a5021979f4b443e40299dd (2026-11-08). The original PR submission changed only ADR and planning documents; subsequent source implementation is recorded in the CI evidence ledger.

**Four additional accepted, width-first Listen visualizer ADRs:** [ADR-0185 Aurora Contours](adr-0185-aurora-contours.md), [ADR-0186 Spectral Lanes](adr-0186-spectral-lanes.md), [ADR-0187 Frequency Constellation](adr-0187-frequency-constellation.md), [ADR-0188 Recent Spectrum](adr-0188-recent-spectrum.md). Owner accepted 2026-11-08. Source and tests are being implemented on PR #33; independent accessibility, real-audio and measured performance sign-off remains open. Together with the original 20, this is **24 accepted decisions**. The existing 140-task checklist remains the original programme and is not automatically checked by adding these ADRs.

**Five further owner-accepted width-friendly visualizer ADRs:** [ADR-0189 Spectrum Skyline](adr-0189-spectrum-skyline.md), [ADR-0190 Glass Threads](adr-0190-glass-threads.md), [ADR-0191 Signal Pins](adr-0191-signal-pins.md), [ADR-0192 Spectrum Mosaic](adr-0192-spectrum-mosaic.md), and [ADR-0193 Afterglow Trails](adr-0193-afterglow-trails.md). Accepted on 2026-11-08 and implemented as WIP on PR #33. All five retain unverified final CI, visual, real-audio and accessibility acceptance gates. Total: **29 accepted decisions** (20 original + 9 additional audio-visualizer decisions). The original 140-task implementation checklist is unchanged until individual tasks satisfy their acceptance criteria.

**Four latest owner-approved landscape visualizer ADRs:** [ADR-0194 Spectral Dunes](adr-0194-spectral-dunes.md), [ADR-0195 Signal Ranges](adr-0195-signal-ranges.md), [ADR-0196 Frequency Mesh](adr-0196-frequency-mesh.md), and [ADR-0197 Split Flow](adr-0197-split-flow.md). With the original two spectrum modes plus thirteen additional choices, **Listen now offers fifteen horizontal visualizers**; the creative-interface programme now has **33 accepted ADRs** (20 original + 13 visualizer decisions). Code is pushed to PR #33; CI, real-audio, accessibility, performance and human review remain separate acceptance gates. The legacy 140-task ledger has not been automatically marked complete.

**Keep earlier MI statuses separate:** ADR-0135–0164 previously recorded 208 source-level Implemented, 4 In progress, 28 Not started and 0 independently Verified in their own published ledger. The new creative-interface proposals concern cross-screen musical object identity, expressive yet honest interaction, meaningful visual handoffs and independent user acceptance; no existing MI implementation is automatically marked a new CI task complete.

---

# Selecta - immersive experience and microinteraction ADR programme (2026-11-07)

**Immersive programme (documentation + implementation on PR #31):** [30 new ADRs, ADR-0135–0164](selecta-microinteraction-roadmap.md); [240 individually tracked tasks](selecta-microinteraction-implementation-checklist.md); [per-task implementation/verification evidence](selecta-microinteraction-evidence.md); [full interaction/motion specification](selecta-microinteraction-motion-matrix.md); [feature preservation map](selecta-microinteraction-feature-parity.md); [verification matrix](selecta-microinteraction-verification-matrix.md); [historical status reconciliation](selecta-microinteraction-status-reconciliation.md); [NO-GO release gates](selecta-microinteraction-release-gates.md).

**Programme status at creation on [PR #31](https://github.com/tochi-mba/selecta/pull/31) (2026-11-07; current counts are in the table at the top):** **30 Accepted decisions (owner acceptance recorded 2026-11-07); 208 source-level Implemented, 4 In progress, 28 Not started; 0 independently Verified.** [Code status map](selecta-microinteraction-code-status.json) and [240-task checklist](selecta-microinteraction-implementation-checklist.md) identify which implementation boxes are checked and what still needs task-specific acceptance. Source baseline was main `525a49cee6b0a02cae7e71dbe3f336a0141ec2d7` after PR #30. Source changes and green tests are not visual approval, assistive-technology acceptance, independent real-audio/performance evidence or proof that a transition sounds good.

**Vision:** Give Selecta an earned sense of musical anticipation and agency: song-first composition; tactile controls; real seam handoff; delightful but restrained discoveries; expressive energy and stem editing; truthful status; calm recovery. Every animation has a cause, an accessible reduced-motion equivalent and an audio/state truth contract. No fabricated artwork, beat alignment, quality scores or success states.

**Preserve current product boundary:** Browser + local-only server, no desktop packager/launcher, native/browser folder-picker bridge, near-term SaaS, account/cloud sync, remote media upload, telemetry or unsolicited UI sounds. Preserve original media, LRCLIB metadata disclosure, one audio owner, draft/revision guards, consented atomic bridge, eight-lane Studio, blinded research and exact FLAC.

**Status caution:** Earlier T/P/S3/S31/S4/EX ledgers are historical and not rewritten here. Existing behavior that resembles a new requirement does not automatically mark it implemented or verified. See [cross-programme status mapping](selecta-microinteraction-status-reconciliation.md).

---

# Selecta - experience-first UI/UX ADR proposal (2026-11-07)

**New documentation-only proposal:** [21 independent new design decisions, ADR-0114–0134](selecta-experience-roadmap.md); [105-item implementation checklist](selecta-experience-implementation-checklist.md); [per-task implementation/verification ledger](selecta-experience-evidence.md); [feature-parity map](selecta-experience-feature-parity.md); [historical status reconciliation](selecta-experience-status-reconciliation.md); [NO-GO release gates](selecta-experience-release-gates.md).

**ADR status at creation (2026-11-07; current counts are in the table at the top):** 21 **Proposed** (not owner-accepted). **New implementation:** 105 **Not started**, 0 Implemented. **New independent verification:** 0 Verified. **Reviewed source baseline:** `main` `6638ec2313ce53843adfaf363306f8e79c4c8c7e` after merged [PR #29](https://github.com/tochi-mba/selecta/pull/29).

**Direction:** Listening effortless; mix creation expressive; expert editing precise; operations quiet. These decisions go beyond cosmetics and independently reconsider navigation, optional mix shaping, card action hierarchy, editor song/seam objects and an audition-first inspector. All are user-testable proposals, not claims of measured failure or approved implementation.

**Owner-directed scope:** **Do not build a desktop launcher/installer, native folder picker or browser directory bridge.** Selecta may move to SaaS much later, but **no SaaS implementation now**. The current browser plus local server must keep working, along with original media safety, audio ownership, routes, drafts, requests, Studio, privacy, studies and exact-revision FLAC.

**Status caution:** The 4.0 tracker was written before merged PR #29. Its 250 unchecked / 0 documented Implemented tasks are historical *tracker entries*, **not** proof of current post-merge code completeness. The new [reconciliation file](selecta-experience-status-reconciliation.md) explicitly preserves older S4/S31/S3/T/P records and requires task-specific evidence before changing any implementation or verification state.

---

# Selecta 4.0 - complete UI/UX overhaul ADR programme (2026-11-07)

**Status at creation (2026-11-07; current counts are in the table at the top): a documentation-only proposal: ADR-0089–0113, 25 Proposed decisions, 250 new S4 tasks Not started, 0 Implemented, 0 Verified.** Baseline: `main` `9b663f9f10212619f27ce67ce82f602347065cbd` after PR #25 and #26 merged. Keep the warm charcoal/cream/electric lime scheme, improve dark and light themes, and preserve all existing functionality, original audio, local-first security, requests, Studio, drafts and FLAC.

**Start with:** [Selecta 4.0 roadmap and full ADR index](selecta-4-roadmap.md) · [250-item implementation checklist](selecta-4-implementation-checklist.md) · [per-task status/evidence ledger](selecta-4-evidence.md) · [feature-parity map](selecta-4-feature-parity.md) · [verification and edge-case matrix](selecta-4-verification-matrix.md) · [4.0 implementation release NO-GO](selecta-4-release-gates.md).

**Status discipline:** Decision status Proposed/Accepted is different from implementation Not started/In progress/Implemented and independent Verified. A documentation PR may merge while every new task remains unchecked. Earlier 3.0/3.1 ADRs and status tables are historic and may contain stale PR-open text; do not automatically mark inherited items complete or superseded. Only later implementing PRs with actual tests, reviewed dark/light screenshots, human AT/usability, real audio, performance and rollback evidence can advance S4 statuses.

---

# Selecta 3.1 - verification-led UI/UX finishing proposal (2026-11-07)

**Status at creation (2026-11-07; current counts are in the table at the top): Proposed decisions: ADR-0078–0088. Selected tasks now In progress on PR #25; 116 tasks: 0 Implemented / 0 Verified. Checkboxes remain open.** This programme follows merged PR #24 and focuses on evidence, visual consistency, listener/creator workflow polish and human acceptance-not another feature rewrite. PR #25 began as documentation-only and now includes multiple scoped frontend/test changes and review-only visual CI artifacts, without human verification.

Start with the [3.1 roadmap and ADR index](selecta-3-1-roadmap.md), [116-item checklist](selecta-3-1-implementation-checklist.md), [verification matrix](selecta-3-1-verification-matrix.md), [evidence ledger](selecta-3-1-evidence.md), [unapproved visual-review candidates](selecta-3-1-visual-review.md), [source surface inventory](selecta-3-1-surface-inventory.md), [NO-GO release readiness](selecta-3-1-release-readiness.md) and [research notes](../research/selecta-3-1-polish.md). Prior ADR-0001–0077 and T/P/S3 trackers are preserved. **Historical 3.0 "PR #24 open" statements in older files are stale after the merge and must be reconciled against code/CI before any status is advanced.**

---

# Selecta 2.0 - UI/UX architecture decision records

## Selecta 3.0 - full experience overhaul proposal (2026-11-07)

**Status at creation (2026-11-07; current counts are in the table at the top): Decision status Proposed. Implementation status In progress on PR #24; not Verified.** See the [new roadmap and ADR index](selecta-3-roadmap.md), ADR-0047–0077, [258 individually tracked work items](selecta-3-implementation-checklist.md), [feature preservation map](selecta-3-parity-matrix.md), [verification plan](selecta-3-verification-matrix.md), [evidence ledger](selecta-3-evidence.md) and [research notes](../research/selecta-3-overhaul.md).

This programme began **documentation only**, but PR #24 now includes runtime, audio, API, frontend and test changes. Its historical roadmap/checklist status summaries are not complete implementation evidence. Retain the warm black/cream/lime identity and the complete functional preservation contract while proposing an extensive navigation and workspace overhaul. Merging this proposal does not itself approve any decision or mark an implementation task complete.

Earlier ADR-0001–0046 history is retained. Older headline status summaries may be stale: PR #23 has merged, but actual implementation and verification evidence must be reconciled before any new code work.

## New UI/UX polish programme (2026-11-06)

The [polish roadmap and ADR index](polish-roadmap.md) adds ADR-0033–0046 and a separate [143-task implementation checklist](polish-implementation-checklist.md). Every new decision is **Proposed** and every new implementation is **Not started**. This is a documentation-only proposal; it does not reset or complete the older programme below.

See the [polish verification matrix](polish-verification-matrix.md), [evidence ledger](polish-implementation-evidence.md) and [research notes](../research/ui-ux-polish.md). Historical summary statements below belong to the original programme; use its linked evidence and source inspection to reconcile them, not as the status of this new plan.

## Original programme

**Document decision status: Proposed**  
**Overhaul implementation status: In progress ([#22](https://github.com/tochi-mba/selecta/pull/22))**  
**Proposed date: 2026-11-06**

These documents propose a complete future redesign with full functional preservation. They do **not** implement the redesign, update the backend, modify audio behaviour, replace current tests or constitute evidence that any feature has shipped. Review and separately accept each decision before implementation.

## Vision and non-negotiable preservation

Selecta remains an offline/local-first DJ for the user's own music. Listening is effortless; creation and technical details are available on demand. Keep the existing warm dark/cream/electric lime identity, blue request semantics, warning orange, the current transition engine, drafted mixes, live requests with bridge approval, stem editing, word/harmonic discovery, evaluation and real FLAC export. Never trade away user intent, privacy, data integrity or audio correctness for visual polish.

## Dual status model

- **Decision status:** Accepted → Accepted; or Rejected / Superseded with rationale.
- **Implementation status:** Not started → In progress → Implemented → Verified.
- **Implemented** means code and its required tests have merged; **Verified** additionally requires recorded acceptance, regression, accessibility and audible evidence as applicable.
- Documentation can be merged while every decision remains Proposed and every implementation remains Not started.
- Any implementing PR updates the ADR, this index, feature parity, roadmap and tests with explicit PR/commit evidence. Never mark an item done based on a plan, screenshots or mocked success alone.

## ADR index

| ADR and decision | Decision status | Implementation status | Phase |
|---|---|---|---|
| [ADR-0001 - Product contract, scope and no-regression guarantees](adr-0001-product-contract-and-parity.md) | Accepted | In progress | 0 |
| [ADR-0002 - Contextual navigation, routing and persistent player shell](adr-0002-routing-and-shell.md) | Accepted | Implemented | 2 |
| [ADR-0003 - Semantic design system retaining Selecta's colours](adr-0003-design-tokens-and-brand.md) | Accepted | In progress | 1 |
| [ADR-0004 - Reusable controls, overlays, status and undo](adr-0004-interaction-primitives-and-notifications.md) | Accepted | In progress | 1 |
| [ADR-0005 - Typed API state, revisions and optimistic mutation consistency](adr-0005-domain-state-mutations.md) | Accepted | In progress | 3 |
| [ADR-0006 - Web Audio transport, seeking and Media Session semantics](adr-0006-audio-transport-and-media.md) | Accepted | In progress | 4 |
| [ADR-0007 - Coordinating main player and all audition audio](adr-0007-audio-focus-ownership.md) | Accepted | In progress | 4 |
| [ADR-0008 - Listen composition, waveform and next-transition clarity](adr-0008-listen-screen.md) | Accepted | In progress | 4 |
| [ADR-0009 - Synchronized lyrics, lyric focus and fullscreen Stage](adr-0009-lyrics-and-stage.md) | Accepted | In progress | 4 |
| [ADR-0010 - Vibe discovery, featured choice and build preparation](adr-0010-mix-discovery.md) | Accepted | In progress | 5 |
| [ADR-0011 - Energy curve, duration, transition feel and destination scope](adr-0011-steering-and-energy.md) | Accepted | In progress | 5 |
| [ADR-0012 - My Mixes projects, draft operations and render queue](adr-0012-drafts-and-queue.md) | Accepted | Implemented | 6 |
| [ADR-0013 - Song/seam arrangement timeline and stable edit scope](adr-0013-edit-timeline.md) | Accepted | In progress | 6 |
| [ADR-0014 - Seam inspector, cues, previews, fallbacks and auditing](adr-0014-seam-inspector.md) | Accepted | In progress | 6 |
| [ADR-0015 - Live Requests, route consent and atomic bridge joining](adr-0015-requests-and-bridges.md) | Accepted | In progress | 7 |
| [ADR-0016 - Stem Studio 64-cell creative workstation](adr-0016-stem-studio.md) | Accepted | In progress | 8 |
| [ADR-0017 - Library scale, filters and canonical mix readiness](adr-0017-library-scale-and-readiness.md) | Accepted | Implemented | 9 |
| [ADR-0018 - Analysis overrides and secure library-source management](adr-0018-library-corrections-and-folders.md) | Accepted | In progress | 9 |
| [ADR-0019 - Word-link discovery and harmonic staged auditions](adr-0019-discover-words-and-harmony.md) | Accepted | In progress | 9 |
| [ADR-0020 - Workshop, background processing, queue and cache transparency](adr-0020-workshop-and-storage.md) | Accepted | In progress | 10 |
| [ADR-0021 - Blind A/B evaluation protocols and reliable submission](adr-0021-blind-listening.md) | Accepted | In progress | 10 |
| [ADR-0022 - Rendered FLAC export and artifact lifecycle](adr-0022-flac-export.md) | Accepted | In progress | 6 |
| [ADR-0023 - WCAG 2.2 AA, screen readers and keyboard conventions](adr-0023-accessibility.md) | Accepted | In progress | 1–12 |
| [ADR-0024 - Mobile, tablet, wide-screen and high-zoom workspace design](adr-0024-responsive-workspaces.md) | Accepted | In progress | 2–12 |
| [ADR-0025 - Local-only security, privacy and filesystem boundaries](adr-0025-local-privacy.md) | Accepted | Implemented | 3–13 |
| [ADR-0026 - Additive backend contracts, stable identifiers and feature detection](adr-0026-api-compatibility.md) | Accepted | In progress | 3–10 |
| [ADR-0027 - Truthful AI explanations and musical feedback](adr-0027-explanations-and-feedback.md) | Accepted | In progress | 4–10 |
| [ADR-0028 - Backend-offline recovery, conflicts and multiple tabs](adr-0028-recovery-and-multitab.md) | Accepted | In progress | 3–12 |
| [ADR-0029 - Regression strategy, real audio fixtures and release quality gates](adr-0029-testing-and-quality.md) | Accepted | In progress | 0–13 |
| [ADR-0030 - Incremental migration, rollback and ADR status governance](adr-0030-migration-and-release.md) | Accepted | Implemented | 0–13 |
| [ADR-0031 - Installed PWA, browser features and platform integrations](adr-0031-pwa-and-browsers.md) | Accepted | In progress | 2–13 |
| [ADR-0032 - Privacy-safe diagnostics and truthful background-job feedback](adr-0032-diagnostics-and-operations.md) | Accepted | In progress | 10–13 |

## Planning and verification artifacts

- [What's done, task by task](implementation-evidence.md) - all 279 tracker tasks.
- [Implementation roadmap and release gates](implementation-roadmap.md) - phase by phase.
- [Feature preservation and no-regression matrix](feature-parity.md) - every feature and where it now lives.
- [Existing/new test and edge-case matrix](test-coverage-matrix.md) - which suite covers what.
- [Current acceptance ledger](../acceptance.md) records existing, measured behaviour and limits; do not overwrite it with speculative future success.
- [UI/UX research notes](../research/ui-ux.md) give precedent and documented uncertainty.

## How to maintain these ADRs

1. Record the implementation issue/PR and dependencies in the relevant ADR status history.
2. Decide Accepted, Rejected or Superseded explicitly; docs existence does not imply acceptance.
3. Add implementation PRs incrementally; keep every capability in the parity matrix.
4. Update tests and acceptance evidence before moving from Implemented to Verified.
5. Do not remove source features or weaken behavioural tests merely to make a new layout seem complete.
6. Treat audio continuity, wrong-mix edits, request atomicity, source-file safety, a11y, export correctness and localhost protections as release blockers.

**Current status of the whole Selecta 2.0 programme: Not started. This PR is documentation-only.**
