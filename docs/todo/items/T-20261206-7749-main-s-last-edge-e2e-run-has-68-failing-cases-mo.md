---
id: T-20261206-7749
title: Main's last Edge E2E run has 68 failing cases, most with no item
area: ci
status: doing
priority: now
who: claude
created: 2026-12-06
source: to-do clear, lane ui, 2026-12-06
commit:
---

The last main run that reached the browser jobs, run 47438333407 on 2026-12-04 (3ff75504), failed 68 cases in 3 of the 4 Edge E2E shards. Later main runs (47588650512 on 2026-12-06) stopped at the web job, so they say nothing about the browser suite, and the to-do branch's runs are cancelled by the next push before the browser jobs finish. By file: mp-0276-surface-depth (7), library-row-estimate (6), mp-0277-icon-geometry (5), sf0207-thread-forms (4), mp-0274-optical-alignment (4), lx-library (4), mp-0280-navigation (3), mp-0275-typography (3), lx-lucy (3), visual (2), uf-0387-input (2), mp-0279-component-gallery (2), mp-0278-css-ownership (2), fp-0271-paired-states (2), finishing (2), and one each in uf-creation-entry, t0265-constrained-profiles, stage-current-line-fit, spacing-rhythm, sf0201-theme-gallery, sf-studio-stress, sf-flow-create, s4-mix-actions-and-health, s4-density, s3-editor-targets, mp-0284-listen, mp-0281-mini-player, micro-polish-geometry, mi-0162-performance, layout-sweep-states, gp-polish and flow-narrow. Already handled on feat/todo-clear: gp-polish (T-20261201-d19a), layout-sweep-states (T-20261201-bd41, T-20261201-b1a1), the gallery's duplicate Primary behind part of mp-0279 (T-20261129-eede). Carried elsewhere: library-row-estimate (T-20261201-dbaf), lx-lucy (T-20261201-b66a). Every other file has no item. Many of them measure 320 px layouts, focus rings and icon geometry, so one shared change (the 320 px menus and tooltips fixed in c27cd9de, or the Space Grotesk title face in 37d4c559) may account for several. Good: a full Edge E2E run on the merged branch, then each remaining failure decided (page wrong or spec out of date, naming the commit that changed the design) until all four shards are green.
