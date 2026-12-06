---
id: T-20261130-ec66
title: The device list is drawn again every 15 s because last_seen_at moves
area: shell
status: open
priority: later
who: claude
created: 2026-11-30
source: web optimisation sweep 2026-11-30 (branch perf/sweep-web)
commit:
---

devices/useHoldings.ts stores the answer of /api/local-media/holdings every 15 s, and each answer is a new list whose last_seen_at differs, so the whole Cloud shell is drawn again 4 times a minute with nothing changed (measured in jsdom: 22 draws a minute remain on an idle Make a Mix page after cloud.idle_rest, of which 4 are these, 6 are the account read by the events fallback when the stream is blocked, and the rest follow room requests). Good looks like: the hook keeps the list it had when nothing a page shows has changed (last_seen_at is only used for 'last open' words on a device that is not here), and CloudShell.tsx stops handing one large new object to every page on every draw (memoise CloudShellPagesContext or split it), so a draw of the shell does not redraw the open page. On the Library with 3,000 songs one draw of the shell costs about 68 ms in jsdom (112 rows on screen, 3,500 nodes; the list is already paged, so it needs no windowing).

2026-12-06: Triage 2026-12-06: first half is done: sameDevices in web/src/devices/useHoldings.ts:34 ignores last_seen_at ticks (85ea484c). The second half, CloudShell.tsx handing one new large context object to CloudShellPages on every draw (CloudShell.tsx:843), is still open.

2026-12-06: Triage 2026-12-06: a web code change; nothing here needs the owner.

2026-12-06: Lane ui, 2026-12-06, looked and left: memoising the at object alone would not stop a single page draw, because CloudShell.tsx rebuilds many of its fields on every draw: moreItems (a .filter), cloudStorage, shared (an object from status), playWays, connect (a new ConnectMusic element), speakerLine (speakerSwitch.chip('page')), plus whatever useRemote, usePlayOn, useWhereToPlay and useShellSpeaker return. The fix is to make each of those stable (useMemo on its own inputs, or move the derived ones into CloudShellPages), then memo(CloudShellPages) with the memoised at, and prove it with a jsdom harness that draws the whole shell (none exists; the idle-rest test draws only the player hook).
