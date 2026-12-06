---
id: T-20261130-0241
title: Every visitor downloads 326 KB of CSS before the sign-in page draws
area: shell
status: open
priority: normal
who: claude
created: 2026-11-30
source: web optimisation sweep 2026-11-30 (branch perf/sweep-web)
commit:
---

The entry stylesheet (dist/assets/main-*.css) is 325.8 KB (52.1 KB gzip) and the signed-out Cloud page pulls 365.8 KB of CSS in all (it was 472.5 KB before the sign-in page stopped importing the account pages), measured from the build manifest. It holds the styles of every page of the local app and the shared shell; the sign-in page uses a small part. Stylesheets block the first paint. Good looks like: main.tsx imports only the tokens, the base and the gate styles, and each page's stylesheet is imported by the page (so it travels with that page's chunk). What share the sign-in page really uses was not measured (it needs a coverage run in a browser).

2026-12-06: Triage 2026-12-06: a build and styling change; nothing here needs the owner.
