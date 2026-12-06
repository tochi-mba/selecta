---
id: T-20261206-2180
title: A catalogue song no device lists and with no cloud copy is called On your device in the libraries report
area: storage
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

web/src/cloud/migration/ReconciliationPanel.tsx puts every catalogue song with no upload in Only on your devices, with the reason 'Added on a device, with no copy in your cloud library. That is fine: it plays from the device.' A song whose devices have not listed it in the last 30 days (store.availability_counts, AVAILABILITY_TTL_SECONDS), or whose cloud copy was removed after its device played it from the cloud library only, has available_on 0 and plays nowhere now, so that reason is not true for it. Good: such a song is named as on no device now, with what brings it back, and the report's count says so.
