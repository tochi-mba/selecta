---
id: T-20261207-37dd
title: Put 25 stranded web doc comments back on the code they describe
area: docs
status: open
priority: later
who: claude
created: 2026-12-07
source: smell audit second pass, lane C1, 2026-12-07
commit:
---

T-20261207-da4e merged the doc blocks stacked over one declaration (parameter and field notes). 25 stacked pairs remain where the first block describes code that moved away (a file header or a doc for another declaration sits right above an unrelated one), so the editor shows the wrong text: web/src/cloud CloudLibrary.tsx, CloudShell.test.tsx, CloudShellNotices.tsx, ConnectMusic.test.tsx, ConnectMusic.tsx, DeviceMusicEmpty.tsx (2), deviceMusicGate.ts, deviceMusicPlayer.ts (312, 531), deviceMusicRequests.ts, stems/stemsCopy.ts, stems/types.ts, venue/VenueFallback.tsx; devices/usePlaybackDevice.ts (2); dsp/seamProvider.ts; dsp/workers/spawn.ts; harness/UploadGallery.tsx; rooms/qr.ts; test/cloudAccount.ts; views/InterfaceChoices.tsx, Links.tsx (2), NowStrip.tsx, PhoneEditor.tsx. Find them: two /** */ blocks with only a newline between. Good: each block sits on the declaration it documents (or becomes a plain file comment with a blank line after it), and none is left stacked.
