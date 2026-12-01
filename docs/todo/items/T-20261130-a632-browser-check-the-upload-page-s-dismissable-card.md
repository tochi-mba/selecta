---
id: T-20261130-a632
title: Browser-check the upload page's dismissable cards and plain-words trouble on staging
area: storage
status: open
priority: normal
who: claude
created: 2026-11-30
source: PR #210 upload audit 2026-11-30
commit:
---

After PR #210 deploys to staging: open Upload music with the owner's three songs that said 'Reservation ... was expired'. Try them again (they should be kept: the server takes the lapsed hold again) or Dismiss (the card goes and the hold is let go). Check every card has Dismiss at 375 and 1280 wide, no id or reservation appears anywhere, and Dismiss on 'already in your library' never deletes a song.
