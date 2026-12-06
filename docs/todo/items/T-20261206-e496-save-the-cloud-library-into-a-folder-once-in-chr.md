---
id: T-20261206-e496
title: Save the cloud library into a folder once in Chrome on staging
area: storage
status: open
priority: high
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

T-20261129-744e fixed the save-to-this-device run and checked it against the real cloud app's routes, but no real browser has written into a real folder with it. On staging, with an account that has a few uploads (one over 64 MB, one already in a subfolder of the chosen folder): switch Music storage to On this device, choose a folder, and watch Account count down to zero and the switch complete; stop a run part way (reload) and check the next run carries on from what is left; check every saved file opens and matches its upload. Machine-checkable, so Claude runs it in the final browser pass.
