---
id: T-20261206-9028
title: Product modules that ADRs cite as done but no page uses: wire each in or retire it with its ADR rows
area: shell
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane smells-web, 2026-12-06
commit:
---

The 6 Dec smell scan (T-20261206-7502) found these used only by their tests, each named as evidence in ADR checklists: web/src/state/workState.ts (UF-0371-01's nine-word async vocabulary; no page maps its work onto it), useLoaded in web/src/state/async.ts (pages use operationId only), labelFor and violatesHonesty in web/src/dsp/honesty.ts (ADR-0459 BF-0459-08 honest labels; no surface calls labelFor and the copy audit imports copy.ts's own BANNED_CLAIMS), and makeSeamProvider in web/src/dsp/seamProvider.ts (the main-thread twin of makeWorkerSeamProvider, which is what the product runs; seamProvider.test.ts tests the twin). Good: each is either used by the surfaces its ADR describes, or deleted with its tests (moving any test of shared logic onto the code the product runs) and the ADR rows corrected.
