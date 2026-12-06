---
id: T-20261124-a096
title: The Nothing has changed for you note fills the top of every page until dismissed
area: shell
status: done
priority: normal
who: claude
created: 2026-11-24
source: staging walkthrough 2026-11-24, Rooms
commit: 3bf2ce82
---

On Rooms, Library and Lucy the note pushes the page's own content below the fold. Show it once, compact, or only on the first page after sign-in.

2026-12-06: 2026-12-06, lane ui: the compact form is now the only one. CutoverNotice draws one line with Dismiss in every layout (the line existed only under cloud.page_layout, off by default); the card and its styles are gone. Its words now say what is still theirs and that Make a Mix changed, rather than 'work as before'. Tests updated: CutoverNotice, NoticeStack and the staging walkthrough. Left for the e2e-cloud lane: web/e2e-cloud/bf-accessibility.cloud.ts:95 still looks for the card's region 'Nothing has changed for you'; it should find the line (role status) and its Dismiss button.
