---
id: T-20261126-528f
title: A Free host tries one Room: the first room is on us
area: rooms
status: done
priority: high
who: owner
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 891d1ba4
---

Rooms are the clearest reason to buy Premium, and nobody could feel one before paying: a Free account saw only a locked card. Parties happen a few times a year, so a 7-day trial clock often runs out before the party (research: docs/research/worth-paying-for.md, sections 3.2, 4.3, 4.5 and 6).

**Decision (owner, 2026-11-26): the first room is on us.** Of the three choices put to the owner (a reverse trial counted in events, a one-off party pass, or keep Rooms locked), the owner chose the first. Every workspace on a plan without Rooms may open ONE room on Premium's room terms (the same guest cap, length and request rate), free, with no card, once per workspace ever. It is counted in events, not days. After that room has been opened the Rooms card is the locked teaser again, with the line "You've hosted your free room. Rooms are part of Premium." and the way to Premium. It must resist abuse: tied to the workspace, still spent if the room is closed early, counted on the server, never given back by deleting and re-creating something, and inside the existing new-account controls (docs/saas/12-security-privacy-legal.md, 12.6).

**Built 2026-11-29, flag `rooms.first_free` (on by default; off, everything is as before).**

- Server: `src/selecta/rooms/first_free.py` and the table `room_free_grants` (migration `rm0528free01`). The room is spent in the transaction that opens it, so two presses open one room and a room that fails to open spends nothing. It stays spent whatever happens to the room. `POST /api/rooms` answers 403 `free_room_used` once it is spent. `GET /api/account` says `rooms.first_free`: `available`, `in_use` or `used`; `GET /api/rooms/current` adds the terms; each room says whether it is the free one.
- The account is entitled to the Rooms flags while the free room is available, open, or ended less than a day ago (`flags/cloud_gate.py`), so every existing gate, every guest feature and a paired screen treat it as a host with Rooms. The day after is so the host and their guests can read tonight in numbers; no second room can be opened in it.
- Pages: the Rooms card (`web/src/rooms/RoomsCard.tsx`, on the overview and the Account page) reads "Host your first room free", then "Your free room is open", then the locked teaser with the honest line. The room page says before the press that the room is free, its terms, and that it is used once it opens; inside the room the host sees one line, once, and Close says that closing uses it up; afterwards the page keeps tonight in numbers beside the plain line.
- Abuse: one per workspace, one per person who owns a workspace, one per verified email (a keyed hash, `+tag` taken off). The owner's email must be verified. An organisation never gets one. Staff rules on the flag apply (kill switch, minimum account age, off for named accounts). Every claim writes an audit row, `rooms.first_free.claimed`.
- Tests: `tests/test_cloud_rooms_first_free.py` (26), `web/src/rooms/RoomsCard.test.tsx`, `web/src/rooms/RoomPanel.firstFree.test.tsx`, and a browser test in `web/e2e-cloud/devices.cloud.ts`.

**Two things decided while building, for the owner to overrule if they read it differently.**

1. Standard gets the free room too. The decision says "every Free workspace"; it is built as every workspace whose plan has no Rooms, which is Free and Standard. Leaving Standard out would mean a paying member could try less than a free one, and a Free member who moved to Standard before a party would lose the room they had. To make it Free only, `first_free.extra_flags` and `first_free.entitlement` need one check of the plan's id.
2. Deleting the account and coming back. Everything about a free room is deleted with its account, as everything else is. Someone who deletes their account, waits the 30 days until it is erased and signs up again with the same email would get another free room. Closing that means keeping a keyed hash of the email after erasure, which the privacy notice does not allow for today. It is built and tested behind `rooms.first_free_memory`, off, and waits for the owner and the lawyer: T-20261129-7a91.

**Left for someone else.** In the one shell the Rooms page is "not part of your account" for a plan without Rooms, so a day after the free room the host cannot reach tonight in numbers any more, and a host who downgrades with a room open cannot reach the room: T-20261129-2b49. The plan cards can say "first room free" on Free and Standard using the flag `rooms.first_free` (the plans agent has its name).

2026-11-29: Owner, 2026-11-29 ("I trust your judgement on all these"): the two things decided while building stand. Standard gets the free first room as well as Free, and the host keeps a day's grace after the free room ends. Signing up again after erasure is not blocked until the lawyer answers (T-20261129-7a91). Recorded in docs/research/worth-paying-for.md section 7.
