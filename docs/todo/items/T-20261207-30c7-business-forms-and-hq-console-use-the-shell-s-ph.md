---
id: T-20261207-30c7
title: Business forms and HQ console use the shell's phone and tablet edges
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane docs, 2026-12-07
commit:
---

Width queries in web/src stylesheets: the shell's phone edge is max-width 760px with min-width 761px above it (about 40 and 13 uses: tokens.css, shell.css, cloud-shell.css, cloud-ui.css, feel-shell.css, listening.css and the Cloud sheets), mirrored by views/Now.tsx. Business uses its own: business/forms/forms.css max-width 767px and business/console/console.css max-width 1023px, mirrored by business/console/HqConsole.tsx useMediaQuery('(max-width: 767px)') and '(min-width: 768px) and (max-width: 1023px)', and listed in LEGACY_WIDTHS in web/src/styles/breakpoints.ts. Same intent (an upright 768px iPad is not a phone), so the chosen values are: phone at or below 760px, tablet 761px to 1024px (the shell's rail edge and the Library fold). The move needs HqConsole.tsx and breakpoints.ts (LEGACY_WIDTHS drops 767 and 1023) with forms.css, console.css and the MP-0278-06 register rows in docs/adr/completion/css-ownership.md, in one commit, checked by styles/breakpoints.test.ts, css-ownership.test.ts and the business layout sweep. The docs lane could not edit .ts/.tsx, so it is filed. Good: one phone and one tablet width across shell and Business.
