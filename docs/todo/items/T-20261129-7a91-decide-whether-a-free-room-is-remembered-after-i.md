---
id: T-20261129-7a91
title: Decide whether a free room is remembered after its account is erased
area: rooms
status: open
priority: normal
who: owner
created: 2026-11-29
source: T-20261126-528f, the first room is on us (rooms.first_free)
commit:
---

A workspace's free room is spent once per workspace, once per person and once per verified email (a keyed hash, so an alias such as name+party@ is the same mailbox). All of that is deleted with the account, as everything else is. So one path is still open: delete the account, wait the 30 days until it is erased, sign up again with the same email, and host another free room. A new email address gets a free room at once in any case, so this is the slower of two ways round.

Closing it means keeping one thing after erasure: a keyed hash of the email and the date, in its own table (room_free_spent), with no account, workspace or room beside it. It is built and tested, behind the flag rooms.first_free_memory, and OFF, because the privacy notice draft says a deleted account is erased after 30 days and names no exception.

What the owner needs to do: ask the lawyer (with the Rooms reviews, T-20261125-f0d1) whether SelectaDJ may keep that hash to stop a second free room, for how long, and what the privacy notice must say. If yes: add the line to the notice, then run with SELECTA_FLAGS=+rooms.first_free_memory. The Rooms sweep then also copies in every free room already hosted, within a minute. If no: leave it off; nothing is kept. Turning it off later stops new rows and stops them being read; the rows already kept stay until someone deletes them (DELETE FROM room_free_spent).

2026-11-29: Owner, 2026-11-29 ("I trust your judgement on all these"): decided for now that signing up again after erasure is not blocked, so rooms.first_free_memory stays off and nothing is kept after an account is erased. This item stays open only for the lawyer's answer on whether the hash may be kept, for how long, and what the privacy notice must then say.
