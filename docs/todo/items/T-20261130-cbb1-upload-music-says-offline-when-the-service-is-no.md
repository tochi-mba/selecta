---
id: T-20261130-cbb1
title: Upload music says offline when the service is not answering
area: storage
status: open
priority: high
who: claude
created: 2026-11-30
source: owner, staging 2026-11-30
commit:
---

When the API stops answering (a restart, an overloaded instance), the Upload music page says 'You are offline. Uploads carry on by themselves when the connection is back.' The member's connection was fine: the staging API had run out of memory. Good looks like: the page tells a browser that is offline apart from a service that is not answering ('SelectaDJ is not answering right now. Uploads carry on by themselves.'), and the time left is not shown while nothing is moving.
