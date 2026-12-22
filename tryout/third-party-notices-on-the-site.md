---
id: third-party-notices-on-the-site
title: The site serves its third-party notices and the font licence
status: untested
priority: 2
area: legal
gear: [laptop-only, staging-account]
session: cloud-staging
todos: []
added: 2026-12-22
last_tested: ""
---

## Setup

- A deployed build of the web app (staging) made after `web/notices.vite.ts` landed.

## Steps to try

1. Open `/THIRD-PARTY-NOTICES.txt` on the site.
2. Open `/fonts/OFL.txt`.
3. Search the notices for Signalsmith, Space Grotesk, react and onnxruntime-web.

## What good looks like

- Both open as plain text, not as the app's page.
- The notices name Signalsmith Stretch (MIT), Space Grotesk (OFL 1.1) and each shipped package with its licence text or its author and source.

## Edge cases to poke

- Open the notices while signed out.
- Check the Cloudflare `_redirects` rules do not send the path to the app shell.
- Decide whether the app should link to the notices from Account or About; there is no link yet.
