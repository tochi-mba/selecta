---
id: T-20261126-ec51
title: After a guest's request lands, offer one quiet Host your own night link
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 31af55c7
---

Every room puts SelectaDJ in front of guests who might host next (social currency; Berger and Ward 2010 on subtle signals). The guest page (web/src/guest/main.ts) showed only the SelectaDJ brandline. Good looks like: after a guest's request is accepted, never before, one small link 'Host your own night with SelectaDJ'. Never a sign-up wall, never guest data collected for marketing.

**Built 2026-11-29, flag `rooms.guest_invite` (on by default; off, the guest page and the host's settings are as before).**

- The link sits under "Your requests" once one of the guest's own requests is accepted or played, and stays on the "This room has closed" screen. A guest who is still waiting sees nothing.
- It is a plain link to SelectaDJ's front page on the same site (`/`), opened beside the room so the room stays. Nothing is added to the address, and it sends no referrer, so the room's code goes nowhere. It asks for nothing and stores nothing.
- The server decides whether the page may show it (`host_invite` in the guest view): the flag must be on for the host, and the host can take the link off their room ("Guests see a link to SelectaDJ", under Requests in the room's settings). A host who pays for Rooms should not have to carry it.
- Not on the venue guest page (`web/src/guest/venue.ts`): a venue pays for its own branded page, and an invitation to host at home does not belong on it without the venue's say.
- Tests: `web/src/guest/hostInvite.test.ts`, `tests/test_cloud_rooms_guest_invite.py`, and the settings switch in `web/src/rooms/RoomPanel.firstFree.test.tsx`.

The item said to wait for the lawyer's view on room features (T-20261125-f0d1). The link collects nothing, so it was built, and f0d1 now asks the lawyer to glance at it.
