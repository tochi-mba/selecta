---
id: T-20261207-49c6
title: CSS: dead rules in cloud.css, duplicate keyframes, one set of breakpoints
area: shell
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 0479883d0
---

About 15 of 111 classes in web/src/cloud/cloud.css are used nowhere (.cloud-credit, .cloud-top, .cloud-up-next). A plain fade-in exists as five @keyframes (feel-fade-in, feel-lucy-fade, feel-qr-wave, feel-rail-label, feel-scene-enter) and feel-item-in equals feel-nudge. The phone breakpoint is 760px in the shell and 767px in BusinessApp. Good: dead rules gone, one keyframe per motion with the motion inventory and interaction matrix updated, one phone and one tablet width, checked by the layout sweeps.

2026-12-07: 16 dead classes removed from cloud.css and the dead welcome and onboarding selectors from boot.css (template builders checked: cloud-checkout-${phase} kept); feel-lucy-fade, feel-qr-wave, feel-rail-label and feel-scene-enter merged into feel-fade-in, feel-nudge into feel-item-in, motion inventory, interaction matrix and gp-0257 list updated; contrast and collision audits rewritten (no change). Breakpoints listed; aligning Business 767/768-1023 to the shell's 760/761-1024 needs HqConsole.tsx and breakpoints.ts, filed T-20261207-30c7. Tests: 14 style and motion vitest files, smellGuards, overhaulBans, tsc, test_ci_creative_interface, test_gp_0257_low_light, test_s4_contrast_pairs, test_s4_selector_collisions, test_docs_paths pass
