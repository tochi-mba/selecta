---
id: T-20261130-1405
title: Pressing an upload notification on a phone does not open Upload music
area: storage
status: done
priority: later
who: claude
created: 2026-11-30
source: feat/background-upload (cloud.upload_keeps_going)
commit: f164cb19
---

On a phone the finished-upload notification goes through the service worker, which has no notificationclick handler, so pressing it does not open Upload music. Good: the service worker focuses or opens SelectaDJ at /upload when an upload notification is pressed.

2026-12-06: cloud-sw.js has a notificationclick handler: it brings a SelectaDJ tab forward (never a room screen or the kiosk) or opens one at the page the notification names in data.open; an open tab is asked to move itself (uploadAway.ts openFromWorker, so an upload in it carries on) and loaded there only if it does not answer. Upload notifications name /upload (uploadNotice). New web uploadAway.test.ts runs the worker script in a made-up worker and passed.
