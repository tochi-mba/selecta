---
id: desktop-songs-still-decode
title: Every kind of song file in the library still plays in the desktop app
status: untested
priority: 1
area: local-app
gear: [laptop-only, headphones]
session: laptop-5min
todos: []
added: 2026-12-22
last_tested: ""
---

## Setup

- The desktop app from a build that has the ffmpeg change (decodes now read local files only: `src/selecta/audio.py`, `src/selecta/stems.py`).
- A library folder with at least one each of mp3, m4a, flac, wav, ogg or opus, and aiff if you have one.

## Steps to try

1. Scan the folder and let analysis finish.
2. Play one song of each kind from the Library.
3. Make a short mix that joins two different kinds of file and play through the join.
4. Open the stems view on one song so a stem excerpt is cut.

## What good looks like

- Every file is analysed and plays; none is reported unreadable that played before.
- The mix renders and the join sounds as it did before the change.

## Edge cases to poke

- A song whose path is longer than 260 characters on Windows.
- A file on a network drive or a mapped drive letter.
- A `.m3u` or `.txt` renamed to `.mp3`: it should be refused as unreadable, and nothing should be fetched from the network.
