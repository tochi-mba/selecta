---
id: T-20261125-304d
title: Cover the room social edge cases that the browser walk did not reach
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-25
source: browser walk of feat/room-social, 2026-11-25
commit: d92d9a36
---

Edge cases reasoned about but not run: a host switching votes off while one is open; the room reaching its 12 hour limit mid-vote; two host devices pressing Let the room pick at once in a browser; a guest in two tabs; a phone with storage blocked keeping songs; a winner whose file is gone when the speaker tries to add it; the host skipping the song during a vote; 100 phones on one Wi-Fi address tapping hearts. Good looks like one test or browser spec for each, or a note of which existing test covers it.

2026-12-06: tests/test_cloud_rooms_social_edges.py (7 passed) covers votes off mid-round, room ending mid-vote, two presses of Let the room pick, a guest in two tabs, every option gone (void no_song), the host skipping during a vote, and the tap windows for 100 phones on one address; its docstring names the older tests for the rest (storage blocked: web/src/guest/social/keeps.test.ts).
