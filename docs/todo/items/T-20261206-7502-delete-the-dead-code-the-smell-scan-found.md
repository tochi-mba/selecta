---
id: T-20261206-7502
title: Delete the dead code the smell scan found
area: shell
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: 47ef97a2
---

38 web exports no file uses, 5 Python functions nothing calls, and 128 exports in production web modules that only tests use. Good: the unused ones deleted; each test-only one deleted with its test, or moved into a test helper file; tsc, vitest and the Python tests that covered them pass. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06, progress (lane smells-web): 32 of 38 unused web exports, the 5 Python functions and 27 unused imports and locals deleted (f7091d9a); test-only product helpers (a2779720, dafb7618) deleted with their tests or moved into test support, isRefusal and isBusinessPricingPath now used by the product. Left with reasons: test support files, state seams that reset or read module state, registers only tests read, the repair JSON codec halves, the cloud-only feature (T-20261206-1191) and ADR-cited modules (T-20261206-9028). Still to do last, after the Library lane: the six upload and import exports and uploadRunEngine's two unused imports.

2026-12-06: 38 unused web exports, 5 unused Python functions and the dead product among the 128 test-only exports deleted with their tests (f7091d9a, a2779720, dafb7618, 47ef97a2); stemMoves events moved to a test helper; state seams, registers, parity seams and test support files kept on purpose; unfinished features filed as T-20261206-1191 (uploadedHereKeepingCopies kept for it), T-20261206-9028 and T-20261206-0042. tsc -b clean; vitest passed for every touched file (cloudOnly, stemMoves, copyAudit, ConnectMusic, workspace, cloudUploadQueue.egress, folderWatch, uploadAway, uploadRun, importResume and the rest); pytest test_admin_console_safety and test_phase4_analysis_cache passed.
