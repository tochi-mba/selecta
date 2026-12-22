---
id: lucy-keyboard-on-a-real-phone
title: The phone keyboard does not cover Lucy's message box
status: untested
priority: 2
area: lucy
gear: [phone, iphone, staging-account]
session: phones-and-devices
todos: [T-20261124-ed55]
added: 2026-12-22
last_tested: ""
---

## Setup

- Staging, signed in on a real phone. This cannot be emulated.

## Steps to try

1. Open Lucy.
2. Tap the message box and type two lines.
3. Send, then type again while the answer is arriving.

## What good looks like

- The message box and the Send button stay above the keyboard the whole time.
- The newest message stays in view.

## Edge cases to poke

- Landscape.
- The emoji keyboard and a third-party keyboard, which are taller.
- iOS Safari with the address bar at the bottom.
