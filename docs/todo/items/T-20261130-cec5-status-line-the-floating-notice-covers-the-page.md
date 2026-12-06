---
id: T-20261130-cec5
title: Status line: the floating notice covers the page heading while it is up
area: shell
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit: 3bf2ce82
---

With cloud.status_line the one notice that needs a decision floats over the top of the page (the page never moves), so while it is up it covers the top of the page heading until it is answered or set aside. Look at it on staging on Library, Listen and Make a Mix at 375 and 1280 and decide whether the line should sit in the top bar on wide screens instead.

2026-12-06: 2026-12-06, lane ui, decided under the 6 Dec delegation: the open line stays under the top bar, not in it. It sits at the end of the row and at most 560px wide (statusLine.css), so on a wide screen it clears the start of the page heading; on a phone it covers the heading's first line until answered or set aside, which is the price of a page that never moves. What made it cover the heading was the cutover card, three paragraphs floating over the page; it is now one line (T-20261124-a096). The stylesheet's header now says all of this.
