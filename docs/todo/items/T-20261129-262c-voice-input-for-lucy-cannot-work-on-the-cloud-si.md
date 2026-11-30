---
id: T-20261129-262c
title: Voice input for Lucy cannot work on the Cloud site: the site's own policy switches the microphone off
area: lucy
status: done
priority: high
who: either
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: ff50cb6e
---

web/public/_headers sends Permissions-Policy with microphone=() for every page on Cloudflare Pages (web/src/securityHeaders.test.ts asserts it). Lucy's settings in Cloud still offer 'Voice input: Speak instead of typing, where this browser can' (flag lucy.voice has no mode limit and is on), and with it ticked Lucy's message box shows a microphone button. Browsers apply the microphone policy to speech recognition, so on the live site the press should always fail with 'The microphone isn't allowed in this browser. You can type instead.', which blames the browser for our own setting. Not checked in a real browser (the audit could not open one): confirm on staging first. Then decide one of: (a) allow the microphone for our own pages, microphone=(self), and update the header test, or (b) keep the policy and do not offer Voice input in Cloud (add 'voice' to NOT_IN_CLOUD in LucyCloudSettings.tsx and stop passing voice to the composer when lucyTransport() is set). Option (a) loosens a security header, so it is the owner's call; option (b) is code Claude can do.

2026-11-30: Owner approved option (a) via the PR #210 continuation plan, 2026-11-30. microphone=(self) served on the PR preview (curl -I https://83b26097.selecta-4j9.pages.dev). The Booth names a refused microphone plainly (fb0cb1a0). A press on a real device with speech recognition was not tried.
