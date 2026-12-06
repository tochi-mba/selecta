---
id: T-20261129-0ba7
title: The kiosk setup guide link /help/kiosk-setup opens page not found: publish the guide
area: devices
status: done
priority: high
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 3ea7f849
---

Two places link to /help/kiosk-setup in a new tab: the kiosk player's Tap to start screen ('Setting up a player', GUIDE_URL in web/src/kiosk/copy.ts) and the business console's Pair a player form ('Kiosk setup guide: How to turn on autoplay, keep the screen awake and start after a power cut', KIOSK_GUIDE_URL in web/src/business/copy/onboarding.ts, used by web/src/business/forms/PairingCodeEntry.tsx). Nothing serves that address: there is no /help page in the web app, web/public or the API, so both open 'page not found'. The guide itself exists only as docs/business/kiosk-setup-guide.md (ADR-0445 BZ-0445-05). Not changed by the audit, because taking the link away would hide the one thing a venue needs to stop the tap after a power cut. Good looks like: the guide is published at /help/kiosk-setup from the Markdown file by the web build (one source, so the page cannot drift from the doc), in the brand, readable signed out, and a test fails when either link points at an address the build does not produce. Kiosk players are behind business.kiosk, off by default, so this reaches pilot venues only today.

2026-12-06: helpPages.vite.ts makes help/kiosk-setup.html from docs/business/kiosk-setup-guide.md in the build (one source), brand styling, signed out; dev server and e2e server serve it at /help/kiosk-setup; pagesRoutes requires the file. helpPages.test.ts fails if GUIDE_URL or KIOSK_GUIDE_URL is not a built address; a cloud-e2e vite build produced help/kiosk-setup.html.
