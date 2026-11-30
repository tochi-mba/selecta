---
id: T-20261130-fb1f
title: Check Play on across two real devices on staging
area: devices
status: open
priority: high
who: either
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit:
---

Play on was checked with unit tests and on the harness page (/cloud-harness.html?page=speaker) only; the real Cloud stack could not run where it was built. On staging, with a laptop and a phone signed in: move laptop to phone from the phone's mini player (an iPhone answers Waiting for a tap until Play is pressed there), move back with the notice's Move back, move phone to laptop from Listen, carry on from another tab and from a closed tab, and a speaker that stops answering. Each must carry on from the same place in the song and say it moved only once it did.
