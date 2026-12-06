---
id: T-20261129-457a
title: Cloud Lucy: wire memory, lyric snippets and the listening summary, then bring their settings rows back
area: lucy
status: done
priority: normal
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 72428ee9
---

Lucy's settings in Cloud (web/src/views/LucyCloudSettings.tsx) offered three rows Cloud does nothing with: 'Memory and history: Lucy remembers what you tell it and what you listen to' (ticked by default), 'Share short lyric snippets' and 'Share a summary of your listening', under 'These choices send text to SelectaDJ's AI provider'. ADR-0476 says Cloud keeps no memory between conversations and sends no lyrics or listening history 'whatever the setting says'; Lucy's own prompt says the same. The audit took the three rows out (the saved values are kept and sent back unchanged) and the card now says plainly what the AI provider is sent. Good looks like: when Cloud memory, lyric snippets or a listening summary are really built and sent, add each row back in the same change, with a test that the setting changes what is sent. GET /api/lucy-cloud/memory already lists what the provider receives; the card's sentence should then read from it.

2026-12-06: lane lucy: Cloud memory is built (house rules, learning.lucy_memory, on by default) and sent with every plan-path turn, so the server's list of what the AI provider is sent (status, account, settings and GET /api/lucy-cloud/memory provider_receives) now has a memory entry exactly while that flag and the plan path are on; the rules are added and forgotten on their own card. Lyric snippets and a listening summary are never sent in Cloud (ADR-0476), so those rows stay out. New test in tests/test_lucy_cloud_cansee.py passes on PostgreSQL; LucyCloudSettings.test.tsx passes.
