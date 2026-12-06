---
id: T-20261126-761a
title: The reconciliation panel calls every upload from this device Matched on your device
area: storage
status: done
priority: normal
who: claude
created: 2026-11-26
source: ADR-0489; plan two places 6e
commit: ce2dc60b
---

Since uploads from this device join the song they are for (storage.upload_identity, ADR-0489), every upload of a device song has the same content hash as a song on a device, so web/src/cloud/migration/ReconciliationPanel.tsx lists every such upload as Matched, with the reason 'The same audio is on your device, matched by its contents. Mixes that use it can play it from there.' That is wrong for a song now played from the cloud library only (its row left this device's list) and says nothing about where the upload came from. Good: the panel says an upload made from this device is the same song in both places, names a song played from the cloud library only as such, and keeps Matched for hosted songs that were matched to a device import. ADR-0465 BF-0465-02 carries the correction note.

2026-12-06: The libraries report calls an upload made from a device song In both places while a device lists it and Played from your cloud library only once none does; GET /api/assets now says from_device_song; a file added with Add music is Matched only while a device lists its song. ADR-0465 BF-0465-02 and ADR-0489 carry the note. ReconciliationPanel.test.tsx 8 passed; test_cloud_upload_identity.py -k asset_list_names passed (SQLite; PostgreSQL in CI).
