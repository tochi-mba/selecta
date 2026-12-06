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

2026-12-06: lane ui, part done in b6d9ecfe (and cda21acc): the feel system's five page sheets (feel-listen, feel-library, feel-rooms, feel-account, feel-local) no longer load from main.tsx. styles/pageFeel.ts holds them and ui/pageFeelLoad.ts starts loading it just ahead of each root that draws pages (App from RuntimeApp; CloudSignedIn and the offline CloudShell from CloudApp), so their link goes in before every sheet those pages bring. A static import does not work: the bundler folds a CSS-only module into a shared chunk or appends it after the importing chunk's own sheets, which puts it after component sheets it used to precede (checked in the built preload lists). Measured from the build manifest: main.css 344 KB to 292 KB; a signed-out Cloud visit 385 KB of CSS to 332 KB (63 to 56 KB gzip). They now follow typography.css and the Cloud root's sheets (cloud.css, connection.css, business.css); a selector-level check found nothing that changes winner, and page-feel-load.test.ts holds that none of their selectors restates one of those. Still in main.tsx and still downloaded before the sign-in page: the page sheets listening.css, creation.css, operations.css, cloud-shell.css, music-objects.css and glossary.css (about 170 KB of source). They cannot move the same way without work first: icons.css must load after listening, creation and operations (icon-geometry.test.ts), so their icon rules would need to stop depending on load order, and each needs the same check against the sheets it would then follow. Not checked in a browser here: the lead's pass should look at Listen, Library, a room, the account page and the local app's first scan once each.
