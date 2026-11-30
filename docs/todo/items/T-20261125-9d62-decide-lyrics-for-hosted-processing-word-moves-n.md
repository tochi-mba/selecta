---
id: T-20261125-9d62
title: Decide lyrics for hosted processing (word moves need them)
area: legal
status: open
priority: normal
who: owner
created: 2026-11-25
source: docs/engineering/cloud-library-walkthrough.md
commit:
---

Word moves and vocal rides need synced lyrics; Cloud fetches none (doc 10 s10.5), so hosted seams never use lyrics-aware cuts. Decide the lyrics licence before turning lyrics on for hosted processing.

Note 2026-11-29: this also bites the idea cards. Seven ideas choose songs by lyric themes or hooks (Getting ready, Road trip, In your feelings, Falling for you, Sunday morning, Main character, Quiet focus). With no lyrics in Cloud they match nothing, and the page said "Getting ready needs 6 more". They are now left out of the cards while no song has lyrics (`cloud_brain/planning.py` `ideas`); turning lyrics on brings them back.
