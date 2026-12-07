---
id: T-20261125-1b96
title: Owner decision: covers and the QR code on a venue TV left on for days
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-25
source: Edge-case audit, 2026-11-25
commit: f693892c
---

Decisions needed, from the edge-case audit: (1) Should catalogue covers show large on the room display and guest phones at all for venues, given a wrong match or an explicit sleeve would be shown to a room? Option: a venue setting 'Show album covers on the display', off by default for business accounts. (2) The room QR code and the Stage wash are static for hours; on OLED and plasma TVs that risks burn-in. Accept, or add a slow few-pixel drift of the QR and a dimmed idle state? (3) Some TVs overscan 3 to 5 percent; should the display keep a safe margin around the QR and room code? Check on the venue TV: open the room display full screen and confirm the QR and code are fully visible.

2026-12-06: Decided under the owner's 6 Dec delegation, using the owner sheet's recommended answer; reply to undo. Covers off by default on venue screens with a venue setting (screen_covers), rooms.screen_care adds a 5 percent safe margin and a dim after 10 minutes without music, the existing d-drift moves the QR. tests/test_rooms_screen_care.py and web/src/display/care.test.ts passed. Check on the venue TV still worth doing by eye: full screen, QR and code fully visible.
