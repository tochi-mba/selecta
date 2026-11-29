---
id: T-20261129-8d8e
title: Decide whether Lucy's AI provider should be sent the names of a person's devices
area: lucy
status: open
priority: high
who: owner
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit:
---

ADR-0476's decision says only catalogue metadata and the conversation go to the model: 'no device names'. Its own edge cases 22, 23 and 36, and the code (src/selecta/lucy/cloud_world.py), send a 'Right now' block with every message: the names of the person's devices as they named them (a name can be personal, such as 'Ada's iPhone'), which are open, how many songs each holds, which one is playing and how far in, and the songs waiting in an open room. Until 2026-11-29 Lucy's settings listed devices as not sent; the list, the memory page and her prompt now say what is sent, so the words are true. The decision that is yours: keep sending device names (Lucy can then say 'play it on the kitchen speaker'), or send kinds only ('your phone', 'a laptop'), which costs her the ability to name a device. Whichever you choose, the privacy notice must say it (T-20261129-8ee0).
