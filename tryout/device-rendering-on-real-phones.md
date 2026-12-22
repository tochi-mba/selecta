---
id: device-rendering-on-real-phones
title: Device rendering holds up on real phones
status: untested
priority: 2
area: devices
gear: [phone, iphone, headphones, staging-account]
session: phones-and-devices
todos: [T-20261204-d4d6]
added: 2026-12-22
last_tested: ""
---

## Setup

- Staging on a real phone, a mid-range Android and an iPhone if you have both, with on-device rendering on.

## Steps to try

1. Play a mix that renders its transitions on the phone.
2. Watch for the wait before a rendered transition and for heat or stutter.
3. Use the brake and note whether the position shown runs ahead of the sound.
4. Leave and come back the next day.

## What good looks like

- Transitions render in time and play without dropouts.
- The phone stays responsive while rendering.

## Edge cases to poke

- Safari, which always gets the 32 MB clip bound: a long transition.
- A phone that fails the speed gate: it stops measuring for 30 days, so note the date and the phone.
- A render that fails: retries are per visit, so reload and see whether it recovers.
