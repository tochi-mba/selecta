---
id: T-20261126-fd85
title: Name the auto-DJ spell-breakers SelectaDJ avoids, after checking each against the planner
area: branding
status: done
priority: normal
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: 4f92eb11
---

Reviews of Apple Music AutoMix, Spotify AI DJ and djay Automix keep naming the same faults: endings cut off, first verses skipped, clashing pairs, the same songs on repeat, blending over vocals. Promising against them by name is a strong reason to pay, but only where it is true. First check each claim against the planner (src/selecta/planner, mix.settle_chain and its leave_after rule, the vocal sense and FAR_KEYS gates) and write down which ones SelectaDJ really guarantees. Then use only those on the landing page and plan cards.

2026-11-29, checked and built (flag `cloud.welcome_promises`, on by default). Each of the five faults was read against the planner (`src/selecta/planner_core`), the settle rule (`src/selecta/mix.py`) and the browser engine that every Cloud account's mix plays through by default (`web/src/dsp/seams.ts`, `seamScript.ts`, `web/src/cloud/deviceMusicMixes.ts`). A fault is only promised against when every path a member's mix can take rules it out.

1. Full endings: NOT guaranteed. The planner leaves a song at an exit cue (`SongInfo.exit_cues`, after the first chorus and at least 60 seconds in), which can be well before the end. The browser's own pick does play to the end: it starts the overlap on the last eight-bar line that still fits before the final 2 seconds (`phraseExit`), but the last bars are always blended over, and with the account's planner on the exit is the planner's. Not promised.
2. No skipped first verses: NOT guaranteed. The planner chooses between entry cues and scores a chorus highest for moves with no overlap (`_tempo_free_landing`: chorus 0.85, verse 0.7, song start 0.4), so it can enter at a chorus on purpose. The browser's own pick always enters at the song's first beat, but that stops being true for an account whose planner is asked (`cloud.device_analysis`). Not promised.
3. No clashing keys: NOT guaranteed. The planner never offers a move between songs five or more Camelot steps apart (`planner_core/choose.py` `_score`, gate `FAR_KEYS`, movable between 3 and 7 by calibration) and its ordering only places a pair that has a move (`beam.py plan_set`), so a mix it orders has no such neighbours. But the default Cloud mix is ordered on the device with no analysis (the chosen start, the chosen ending, the rest by title), and the browser's own pick does not read key at all. A member can also put any two songs together. Not promised.
4. No repeats: GUARANTEED for a mix SelectaDJ builds. `chooseSongs` lists each song once, and `plan_set` only extends a mix with a song that is not in it (`song.id not in used`). Also guaranteed: a song marked Never play is left out of every mix SelectaDJ builds, on the device (`chooseSongs`) and by the account's planner (`cloud_brain/planning_routes.py`); a start or ending the member chose still plays. Artist spacing (no artist back within ten songs) is the planner's only, so it is not promised.
5. No blending over vocals: NOT guaranteed. With vocals known for both songs the planner refuses a beatmatched blend where both sing for more than 2.5 seconds (1.5 for hip-hop), so up to that much is allowed; with vocals unknown it keeps long overlaps to outro into intro. The browser has no vocal reading at all. Not promised.

Also checked, because it answers "tempo drift on big BPM jumps" from the same list: tempos are matched by time-stretch, never by changing the playback speed (`web/src/dsp/stretch.ts` has no playback-rate path; `src/selecta/render/dsp.py` uses Rubber Band, then a drift correction of under 0.2 percent). So pitch does not follow the tempo. The 30 second settle rule (`LEAVE_AFTER_SECONDS`, `SHORTEST_STAY`) was looked at and left off the page: it holds for every transition the browser schedules, but the planner's rule is about where a song is left, the overlap can begin earlier, and the Desktop rule has two documented exceptions.

On the landing page (`web/src/cloud/welcome/sections.tsx` PROMISES), worded no stronger than the rules: "Play the same song twice: a mix SelectaDJ builds has each song in it once." "Play a song you ruled out: mark a song Never play and SelectaDJ leaves it out of every mix it builds. You can still add it yourself." "Change a song's pitch to make it fit: when two tempos need matching, SelectaDJ stretches time rather than changing the playback speed, so the pitch does not slide with the tempo." `Welcome.test.tsx` fails if endings, verses, keys or vocals are ever promised. The plan cards are the plans agent's: this item changes only the landing page.
