---
id: T-20261201-a8fa
title: Fill genre and year for loose-file imports too, not only watched folders
area: library
status: done
priority: normal
who: claude
created: 2026-12-01
source: Lucy after-this-song investigation, 2026-12-01
commit: a2ba09bc
---

Genre and year now come from device files on import, and a watched folder's check fills them in once for songs it sent before (web/src/media/tagFill.ts). Songs imported from loose files or a plain folder input are not in a watched folder, so this browser can't read them again without the person picking them, and they keep no genre. Good: when such a song next plays from its file on this device (the bytes are open anyway), read its tags and send a fill-only registration, or offer a one-click 'Read genres' that asks for the files once.

2026-12-06: makeResolver onFileOpened (only while tagsRead < TAGS_READ) -> tagFill.fillTagsFromFile, wired in cloudShellMedia under lucy.cloud_tags. web/src/media/tagFill.test.ts and resolve.test.ts pass, tsc clean.
