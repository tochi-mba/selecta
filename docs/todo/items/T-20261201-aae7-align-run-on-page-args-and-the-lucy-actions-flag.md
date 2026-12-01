---
id: T-20261201-aae7
title: Align run_on_page args and the lucy.actions flag entry between the web and server branches
area: lucy
status: done
priority: high
who: claude
created: 2026-12-01
source: feat/lucy-actions-web (web lane of docs/engineering/lucy-actions.md)
commit: c60e4b69
---

The contract fixes run_on_page as {kind, args} but not the args. The web side (web/src/lucy/runOnPage.ts) reads: skip kinds mix.skipTo, skip_to, skipTo or seek, with song_index or index counted from 0, or position counted from 1 as Lucy numbers songs, and an optional title for the card's words; move kinds playback.moveTo, move_to or moveTo, with device_id and/or device (or name, device_name). Anything else is reported to /done as failed in words. When the server branch (feat/lucy-actions-server) lands, check its executors emit one of these shapes, and settle on one in the contract. Also merge src/selecta/flags/lucy.json and docs/flags.md: both branches add lucy.actions; keep the server's entry and regenerate docs/flags.md with uv run selecta flags --markdown docs/flags.md. Good: a skip-to and a move accepted on staging carry out and the card shows the server's result.

2026-12-01: Checked after both branches merged: the server sends run_on_page args device_id and device_name for playback.moveTo (cloud_actions_run.py), which runOnPage.ts reads; mix.skipTo runs on the server's playback channel, so it has no page args. lucy.actions keeps the server's flag entry.
