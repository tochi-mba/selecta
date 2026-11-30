---
id: T-20261129-fd56
title: The will-it-fit warning counts songs that only carry on
area: storage
status: done
priority: later
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit: ee54dbb3
---

Before the start, Upload music compares the chosen songs' bytes with the Cloud storage left. A song that carries on an unfinished upload already has its storage held, so the warning can overstate what is needed. Good: songs matching an unfinished upload by name and size are left out of the sum, and the list marks them as carrying on.

2026-11-30: Songs matching an upload the server holds open (name and size) are left out of the will-it-fit sum, and the ready line says how many carry on.
