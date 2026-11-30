---
id: T-20261129-20f7
title: Learning from room guests is ticked to begin with, and its box has no flag of its own
area: rooms
status: open
priority: high
who: owner
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green)
commit:
---

The DJ engine merge (a5a1846b) added "Let guests' transition reactions shape my DJ engine" to the open-room form, ticked to begin with, and rooms open with settings.learn_from_guests true. The commit calls it opt-in; as built a host opts out. The learning itself sits behind rooms.reactions, but the new box has no flag of its own, so it cannot be taken away without taking reactions away. Owner to decide: ticked or unticked to begin with. Then: a flag for the box (off means it is gone and rooms learn as rooms.reactions always did), and the privacy text says guests' reactions can shape the host's engine.
