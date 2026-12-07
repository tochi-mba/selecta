---
id: T-20261207-49c6
title: CSS: dead rules in cloud.css, duplicate keyframes, one set of breakpoints
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

About 15 of 111 classes in web/src/cloud/cloud.css are used nowhere (.cloud-credit, .cloud-top, .cloud-up-next). A plain fade-in exists as five @keyframes (feel-fade-in, feel-lucy-fade, feel-qr-wave, feel-rail-label, feel-scene-enter) and feel-item-in equals feel-nudge. The phone breakpoint is 760px in the shell and 767px in BusinessApp. Good: dead rules gone, one keyframe per motion with the motion inventory and interaction matrix updated, one phone and one tablet width, checked by the layout sweeps.
