---
id: T-20261126-3767
title: Say on the landing page that no platform can switch your music off
area: branding
status: done
priority: normal
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 4f92eb11
---

Pacemaker, Serato Pyro, Jukestar and djay's Spotify mode all stopped working when Spotify changed its rules. SelectaDJ mixes files the member owns, read on their own device. A short line such as 'Your files. No platform can switch them off.' plus what SelectaDJ keeps (titles, a fingerprint, measurements) answers the fear of lock-in that DJs say keeps them off rented software. Say only what the privacy notice already promises.

2026-11-29, built (flag `cloud.welcome_durability`, on by default): a section on the landing page headed "Your files. No platform can switch them off.", saying SelectaDJ mixes files the visitor already has so no streaming service can remove a song from their set, and "Your files stay where they are. SelectaDJ keeps each song's title, artist and a fingerprint." That last sentence is the empty Library's own promise (`web/src/cloud/DeviceMusicEmpty.tsx` LibraryEmpty) and adds nothing to it. Measurements are not named: the draft privacy notice only speaks of them for uploaded files, so the landing page does not claim anything about them either way.
