---
id: T-20261125-ceb9
title: Copy actions: the icon morphs to a tick
area: shell
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 91506d32
---

Plan 3.0 'Copy actions': each copy button's icon should turn into a drawn tick when the clipboard write really succeeded. Copy buttons live in other screens' files: rooms/RoomShare.tsx, rooms/RoomRecap.tsx, devices/DeviceCheck.tsx, cloud/BrowserDiagnostics.tsx, views/LucyTranscript.tsx, views/WorkshopPanels.tsx, listening-room/RevealScreen.tsx (neutral: component feedback only), business/venue/PeoplePage.tsx, admin/ui.tsx, admin/StripeLive.tsx. Good: they use Action from ui/controls.tsx (which already draws the tick after real success and a danger edge after failure), or a shared CopyButton built on it with a gallery specimen.

2026-12-06: 2026-12-06, lane ui: ui/CopyButton.tsx, built on Action (with tick={false}, a new Action switch for a control that shows its own success), writes to the clipboard and only then turns its new copy glyph into a drawn tick and its words into Copied for 2 s, in the slot the words already had (width measured unchanged in headless Edge, both themes), and tells a screen reader once. A refusal or a page with no clipboard gets the problem toast. Used by devices/DeviceCheck.tsx (it said Record copied even when refused), business/venue/PeoplePage.tsx (said nothing), rooms/RoomShare.tsx and RoomPanel.tsx (one Copied shared by three buttons), rooms/RoomRecap.tsx, listening-room/RevealScreen.tsx (component feedback only, as its neutral rule asks), views/LucyTranscript.tsx, cloud/BrowserDiagnostics.tsx and views/WorkshopPanels.tsx. Gallery specimen: Copy example in the control gallery; CopyButton.test.tsx covers copy, revert, refusal and no clipboard. Left as they are: the staff console (it mounts no Toaster, so the refusal toast would not show; its portal link's false claim is T-20261206-144e) and the guest page's copy (plain DOM, with its own select-and-copy fallback).
