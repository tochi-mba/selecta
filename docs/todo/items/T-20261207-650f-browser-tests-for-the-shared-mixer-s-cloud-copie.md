---
id: T-20261207-650f
title: Browser tests for the shared mixer's cloud copies: an expired link mid-song, and the next song ready in time
area: storage
status: open
priority: high
who: claude
created: 2026-12-07
source: PR #239 Cloud E2E repair, 2026-12-07
commit:
---

web/e2e-cloud/playback.cloud.ts drove the Library's own player (Listen to Song N, now-playing, up-next, an audio element), which was removed with the older Cloud pages (T-20261126-fefe), so it was deleted along with AV-0419-02 and -03 in apa-cloud-audio-owner.cloud.ts. The shared mixer refreshes an expired signed link (web/src/cloud/cloudLibraryMedia.ts, unit-tested in cloudLibraryMedia.test.ts) but no browser test proves SC-0399-03 (an expired link mid-song refreshes once, keeping the song and place) or SC-0399-04 (the next song is fetched before it is needed) against the real e2e server. Good looks like: two Cloud Playwright tests that play a mix of cloud copies on /listen through the shared mixer, expire the links with /test/expire-urls, and check the music carries on; and that the next song's bytes are fetched before its seam. Then point docs/adr/adr-0399-cloud-playback-proxies.md and the cloud checklist's SC-0399-03/04 evidence at them.
