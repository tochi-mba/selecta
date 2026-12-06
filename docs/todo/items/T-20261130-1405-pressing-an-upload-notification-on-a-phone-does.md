---
id: T-20261130-1405
title: Pressing an upload notification on a phone does not open Upload music
area: storage
status: doing
priority: later
who: claude
created: 2026-11-30
source: feat/background-upload (cloud.upload_keeps_going)
commit:
---

On a phone the finished-upload notification goes through the service worker, which has no notificationclick handler, so pressing it does not open Upload music. Good: the service worker focuses or opens SelectaDJ at /upload when an upload notification is pressed.
