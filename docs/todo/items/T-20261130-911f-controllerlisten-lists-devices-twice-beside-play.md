---
id: T-20261130-911f
title: ControllerListen lists devices twice beside Play on
area: devices
status: open
priority: normal
who: claude
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit:
---

On Listen with nothing playing and no music on this device, ControllerListen still shows its own Play on {device} buttons and Your devices list under the new where-the-music-plays line, which opens the same choices in Play on. Keep one: the big Play on {best device} button can stay as the suggestion, the device list should go to the Play on list.
