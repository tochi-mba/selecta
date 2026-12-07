---
id: T-20261206-e413
title: Checkout consents hash Render's proxy address, not the visitor's
area: billing
status: open
priority: normal
who: claude
created: 2026-12-06
source: Lane Infra, T-20261124-18b2, 2026-12-06
commit:
---

src/selecta/billing/api.py (the checkout route, about line 265) hashes request.client.host into a checkout consent's ip_hash. Behind Render that is Render's own proxy, so every consent records the same address. Good: it uses selecta.visitor_address.client_ip (the one visitor-address function since 18b2, believed from Cloudflare only), tests/test_visitor_address.py's last test drops billing/api.py from its list of socket-peer readers, and a billing test shows two visitors get different hashes. Left to the billing owners because src/selecta/billing/ was another lane's during the to-do clear.
