---
id: T-20261130-8953
title: Fold Where should the music play? into Play on
area: devices
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit: 22f1aad0
---

Pressing Play with several devices able to play still opens the older Where should the music play? dialog (SpeakerPicker.tsx), a radio list with Make this my default. Play on (PlayOnSheet.tsx) is the list for moving music under way. They should be one list: Play on with a Make this my default choice, opened by Play when the rule asks, so a person learns one place.

2026-12-06: Play with several devices able to play opens Play on (useSpeakerSwitch choose) with Make this my default; SpeakerPicker kept only when devices.speaker_picker is off. useWhereToPlay.test.tsx and useSpeakerSwitch.test.tsx pass.
