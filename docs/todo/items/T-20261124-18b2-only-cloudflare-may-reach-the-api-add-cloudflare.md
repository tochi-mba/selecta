---
id: T-20261124-18b2
title: Only Cloudflare may reach the API; add Cloudflare rate rules
area: security
status: open
priority: high
who: owner
created: 2026-11-24
source: docs/saas/CHANGES-2026-11.md item 6
commit:
---

The per-address rate limits trust Cloudflare's visitor address.

2026-12-06: Code half done in 0a58a31e: with cloud.cloudflare_visitor_address (on by default) the API believes cf-connecting-ip only when the nearest public address on the request's path (the socket peer, else the rightmost public X-Forwarded-For entry Render's proxy appended) is in Cloudflare's published ranges, kept in src/selecta/visitor_address.py with their source (https://www.cloudflare.com/ips/) and the date read (2026-12-06); from anywhere else that address is the visitor, so a caller on the bare onrender.com address cannot pick their own bucket. The rate limits, Rooms and kiosks now share that one function. Left for the owner or the lead, nothing in the repo: (1) after the next staging deploy, open app.staging.selectadj.app, then in Render's logs for selecta-api-staging find 'visitor address: the first request from Cloudflare'. If browser traffic logs 'inside the platform' instead, Render did not append the edge to X-Forwarded-For and the API is reading the header as before; tell Claude. (2) The Cloudflare rate rules, which infra/cloudflare/main.tf already holds (staging deploys through hooks and never runs tofu, so apply them with tofu apply -var-file=env/<env>.tfvars, or by hand in the selectadj.app zone, Security, WAF, Rate limiting rules): rule 'API: per-IP burst limit', expression (http.host eq "api.staging.selectadj.app") or (http.host eq "api.selectadj.app") for production, counted per IP (and per data centre), 50 requests per 10 seconds on staging and 200 on production, action Block for 60 seconds; rule 'Room joins: brute-force protection', expression (http.host eq "<the API host>" and http.request.uri.path eq "/api/guest/join"), per IP, 20 requests per 60 seconds, Block for 600 seconds. If the zone's plan refuses a period or block time, use the nearest it offers and change main.tf to match. (3) Optional: refusing the bare onrender.com address entirely needs a Render setting (inbound IP rules or turning off the onrender.com subdomain, if the plan offers either) or an origin secret header; the rate limits no longer depend on it.
