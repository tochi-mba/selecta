---
id: T-20261125-13c6
title: Hosted card says the other tab closed when it only stopped
area: devices
status: done
priority: later
who: claude
created: 2026-11-25
source: hosted polish, walkthrough 8.1
commit: 22f1aad0
---

When another tab takes the hosted mix's sound and later lets go, the card shows 'The tab that was playing closed.' even when that tab only stopped playing. audioTab could broadcast a 'released' message on an ordinary release so the line can say 'The other tab stopped playing.' The app's own OtherTabLine has the same wording gap.

2026-12-06: audioTab broadcasts released on an ordinary let-go (not on close); the carry-on line says The other tab stopped playing. The hosted card no longer exists; OtherTabLine and Play on carry the words. audioTab.test.ts and speakerSwitch.test.ts pass.
