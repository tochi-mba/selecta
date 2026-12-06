---
id: T-20261125-7004
title: Density change morphs the layout
area: shell
status: done
priority: later
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 5187097d
---

Plan 3.2 'Theme and density': the theme change is a circular reveal (built). A density change should morph rather than jump: wrap the density preference change in a view transition the way Shell useThemeReveal does for the theme, from wherever density is chosen (views/InterfaceChoices.tsx, outside the shell worker's files).

2026-12-06: 2026-12-06, lane ui: ui/densityMorph.ts chooseDensity wraps the density preference in one view transition (data-density-morph on the root, a cross-fade at --motion-slow and --motion-ease in styles/feel-shell.css), flushing the change inside it, as Shell's useThemeReveal does for the theme. Both places that choose density use it: the Library's Comfortable and Compact buttons and Interface's Compact rows. With the feel's motion off, without the API, or while a page or theme transition runs, rows change at once. densityMorph.test.ts covers the three paths; in headless Edge one press made one transition and the mark was gone after it. The test's typing fix is bd91469b.
