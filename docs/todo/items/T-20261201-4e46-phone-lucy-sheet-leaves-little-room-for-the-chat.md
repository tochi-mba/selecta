---
id: T-20261201-4e46
title: Phone Lucy sheet leaves little room for the chat
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: mobile chat scroll
commit: 47e43868
---

On a 375x740 phone the Lucy bottom sheet leaves the chat only about 166px once the composer is focused: the header (face, status, New/Booth/Full view) is 144px, the tabs 53px and the composer 187px. The sheet now scrolls correctly, but the chat has little room. Compact the header on phones (fold the tools into the sheet title bar or hide the face once there are messages). Also unverified on a real iOS Safari: touch scrolling inside the sheet, momentum and the address bar.

2026-12-06: Phone header is one row (useMediaQuery max-width 760px): pill face before the first message, none after, status on one line, tools nowrap; vitest in web/src/views/LucyDrawer.test.tsx. Not measured in a browser in this lane; the real iOS Safari check is filed for the owner.
