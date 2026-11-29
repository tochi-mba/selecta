---
id: T-20261125-f0d1
title: Ask the lawyer to cover the room social features in the open Rooms reviews
area: rooms
status: open
priority: normal
who: owner
created: 2026-11-25
source: ADR-0488, plan approved 2026-11-25
commit:
---

ADR-0488 adds five guest features to party rooms and venue rooms: a vote between offered songs, a heart kept on the phone, love and blend taps shown as counts, a dedication picked from a fixed list, and an end-of-night totals card. None takes typed text, photos or the camera. The Rooms legal reviews are still open (SC-0416-07 and BZ-0451-11). When the lawyer looks at Rooms, ask for a view on these five as well: whether a fixed-list dedication shown with a generated nickname, and reaction counts, change the Online Safety Act position, and whether the guest privacy notice needs more than naming votes and reactions.

2026-11-29: two more things for the lawyer to glance at when they look at Rooms.

1. The guest page now shows one small link, "Host your own night with SelectaDJ", after a guest's own request has been accepted (flag `rooms.guest_invite`, T-20261126-ec51). It is a plain link to SelectaDJ's front page: no form, no sign-up wall, nothing added to the address, no referrer, nothing stored, and the host can take it off their room. Guests may be children. Is a link like that fine on a page children may use, and does the guest privacy notice need to mention it?
2. A plan without Rooms may host one room free (flag `rooms.first_free`, T-20261126-528f). To stop the same person hosting several, SelectaDJ keeps a keyed hash of the host's verified email with the record of that room, deleted with the account. Keeping that hash after the account is erased, so the same email cannot come back for another, is built but switched off: T-20261129-7a91 asks whether it may be switched on and what the privacy notice must then say.
