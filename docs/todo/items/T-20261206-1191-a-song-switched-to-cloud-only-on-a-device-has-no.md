---
id: T-20261206-1191
title: A song switched to cloud only on a device has no way back: Play from this device again is never drawn
area: storage
status: open
priority: high
who: claude
created: 2026-12-06
source: to-do clear, lane smells-web, 2026-12-06
commit:
---

UploadToCloudSheet lets the member untick keeping a song playing from this device; the upload queue then calls cloudOnly.switchToCloudOnly and the song leaves this device's list. web/src/cloud/cloudOnly.ts has the way back (playFromThisDeviceAgain), the song facts (cloudOnlyFacts: plays from the cloud only, a newer copy here) and the once-per-device question for songs another device uploaded (otherDevicesQuestion, answerOtherDevices), but since f43a7781 ('the shell drawing that question comes later') no page calls any of them; only cloudOnly.test.ts does. The smell scan (T-20261206-7502) found them used only by tests and left them for this. Good: the song's details on a device say it plays from the cloud library only (and when this device has a newer copy) with a Play from this device again action; the shell asks the other-devices question once, leaving out songs this device uploaded and kept (upload rows with keepHere and outcome uploaded or in_cloud_library); a test drives each from the page.

2026-12-06: 2026-12-06, lane smells-web: the unused upload queue helper uploadedHereKeepingCopies was deleted in 4ed96226 (the new export guard fails on exports nobody names); the rule it held is the one in this item's body: upload rows with keepHere and outcome uploaded or in_cloud_library.
