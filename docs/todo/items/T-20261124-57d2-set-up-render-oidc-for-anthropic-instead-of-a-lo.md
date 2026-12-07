---
id: T-20261124-57d2
title: Set up Render OIDC for Anthropic instead of a long-lived key
area: security
status: done
priority: later
who: either
created: 2026-11-24
source: owner, Render banner 2026-11-24
commit: b9a7ee7e
---

Render-managed OIDC with Anthropic workload identity federation. Read Render's docs first. Likely a small code change.

2026-12-06: Code half: ai/federation.py; with ANTHROPIC_API_KEY unset and the federation ids set (Render writes ANTHROPIC_IDENTITY_TOKEN_FILE), the gateway, eval provider and self-check build the client with no key and the SDK federates; a set key still wins; flag lucy.oidc on. Operator checklist rows added. Console and Render halves filed for the owner as 2bf1. tests/test_ai_federation.py and test_lucy_cloud_health.py pass.
