# Engine audit: on this device and cloud library (2026-12-03, origin/main 36c42769)

The owner asked for an audit of both engines before the DJ craft programme adds six features to
them (see [dj-craft-2.md](dj-craft-2.md)). Two audits read the code at origin/main 36c42769:
one of the cloud library mode, one of the on-device mode. This note records how each mode works,
which moves each can play, and every finding with its severity, where it lives in the code and the
fix. Findings are numbered C1 to C17 (cloud) and D1 to D20 (device).

**Severity** is the writer's reading, not a figure from the audits. **High:** a customer can hear
a wrong result, or money or data is wasted. **Medium:** a wrong or wasteful result in a narrower
case. **Low:** a gap, a comment or a missing test. File references are as the audits gave them;
where an audit gave none, none is invented here. Where the plan names a fix, it is given as the plan states it. Where it does not, the fix is the plain reverse of the finding and is the writer's reading.

## 1. How each mode works

**On this device.** The songs stay on the person's machine, and so does all the work. The browser
analyses each song, splits stems with a local Spleeter model, finds the seams, renders every seam
clip and plays the mix, all with the TypeScript engine and the browser scheduler. Nothing is
rendered in the cloud: **no audio leaves the device.** No waveform and no fingerprint of the audio
leaves it either. The only audio-related thing fetched is the stem model download. What the cloud
planner receives is facts and plans as JSON: per-bar arrays (tempo, beats, key, sections, loudness
and the bar features), seam reports that carry audit facts, and a SHA-256 of each finished clip.
The planner answers with plans; the browser does the rendering.

**Cloud library.** The person's songs live in the account library on the server. A worker
analyses each song and stores its facts. The cloud planner chooses the moves and the seams, and
workers render each seam clip with the Python engine (the same engine the tests and goldens use),
separate stems when a move needs them, run the audit and cache the result. The browser plays the
finished clips with the same scheduler. Exports are joined on the server from the same parts.

The two engines share one planner core and one script format, which is why a bug in a shared file
(the planner or the script) shows in both modes. They differ in who renders: the Python engine in
the cloud, the TypeScript engine on the device. Golden files keep the two in step for the moves
they cover.

## 2. Move support, per mode

**On this device**

- Render, with goldens: blends, sweep, cut, echo, wash.
- Render, no goldens: drop_swap, hp_tension_cut, vinyl_brake, loop_roll, double_drop, loop_room.
- Live playback: vinyl_brake and loop_roll never play live; the live versions are impostors
  (D12). double_drop plays live as bass_swap_blend and the downgrade is not recorded (D11).
- Refused: delay_throw, key moves, and every stem move and word move.

**Cloud library**

- Core moves are plannable.
- vocal_ride needs lyrics found on the device, so it works only where the device sent them.
- stem_arrange is broken on the worker (C5).
- Word moves are never planned.
- The `stems.window` job is never queued.

## 3. Cloud findings (C1 to C17)

**C1. A transition can start before the previous one ends. Severity: high.** In
`hosted_render.py:934` `_timeline` silently drops the later part, and the mix is still counted
ready (`choose.py:599`, `engine_core.py:314`). The person hears a missing transition and the UI
says it is fine. *Fix:* reject `a_source_start < leave_after` in the core loop and in `_stem_take`,
and report such a seam as not usable.

**C2. A near miss beats a passing cut. Severity: medium.** `planner/choose.py:280-284` prefers a
failed near miss to a cut that passes `repair.good_enough`. *Fix:* keep the near miss only if it is
`good_enough` and the cut failed. The same fix applies to the device (D3).

**C3. Server mixes repeat moves. Severity: medium.** The used and recent moves reach the planner
only once earlier seams are ready (`hosted_render.py:866`), and `fallback_candidate` ignores
context. *Fix:* pass the planned neighbours' moves, use a recent-move window of 12, and give
`fallback_candidate` the context; the technique ledger in the foundation commit supplies the rule.

**C4. Seam reuse is dead. Severity: medium.** `hosted_pairs.py:160` imports `artifacts` from the
wrong module, and the error is swallowed, so no seam is ever reused and every pair re-renders.
*Fix:* correct the import and stop swallowing the error.

**C5. stem_arrange can crash on the worker. Severity: high.** It falls into the word-move branch
(`seam_making.py:481`). *Fix:* send it down the stem path.

**C6. Seven core moves ignore their kill switch. Severity: medium.** `recipes/__init__.py:77-111`
does not filter by `move_on`, so a move turned off in the flags is still offered. *Fix:* filter
`all_recipes` by `move_on`; the cut stays locked on.

**C7. The seam hash omits worker flags and the planner version. Severity: high.** A flag change
can serve old audio, and a version bump re-renders and re-charges the person for the same seams.
*Fix:* generalise the craft salt to every render-affecting flag that differs from its default, so
default keys never change; also do not charge re-renders caused by a version bump.

**C8. The auto stem picker always offers vocal_ride. Severity: medium.** `has_vocal_signal` is
true for every hosted song, so the pick fails when there are no lyrics. *Fix:* try picks in order
and fall through.

**C9. A seam job can run about 16 renders plus full-span Spleeter audits inside a 600 s limit.
Severity: high.** The stem cache key includes the scratch path, so nothing is reused, and the
weights are downloaded on first use. *Fix:* key the stem cache by sha, start and duration; set a
render budget per seam job; put the Spleeter weights in the worker image.

**C10. Export butt-joins the parts. Severity: high.** A fresh soxr resampler runs per part, and
the server context adds `leave_after`, which the browser never does (`export_join.py:150-185`,
`hosted_render.py:864`). The exported mix can differ from the one the person heard. *Fix:* 30 ms
crossfades and one shared context builder for playback and export.

**C11. An analysis version bump blocks mixes, and stale facts are kept. Severity: high.**
`hosted_render.py:626` and `hosted_facts`. After a bump, mixes using old facts stop. *Fix:* stop a
version bump from blocking mixes, and make re-sent facts replace stale ones.

**C12. Songs are gained to -1 dBFS sample peak against a -1.1 dBTP clip limiter. Severity:
medium.** This makes a step at joins. Dynamic songs below -14 LUFS also fail entry-level checks.
*Fix:* limit only the overlap, with gain exactly 1 at clip edges, in both engines. Raising dynamic
songs to -14 LUFS is a to-do.

**C13. The hosted key is chroma only. Severity: low.** `engine_handlers.py:173`. S-KEY cannot ship
(non-commercial weights). Already decided under T-20261125-9e2e: cloud keeps the chroma key. A
confidence for it is T-20261201-255e.

**C14. vinyl_brake reads meta outside the cache key. Severity: medium.** The engine reads meta that
the key does not cover, so two different brakes can share one key. *Fix:* move the brake into
the script's `fx` dict, which is part of the key.

**C15. The shared clip cache is unused. Severity: low.** On a hit it returns zero dry sides
(`seam_cache.py:336`). *Fix:* a to-do.

**C16. `gain_db` is unclamped but the timeline clamps it to [-60, 24]. Severity: low.** A value
outside that range is heard clamped while the audit saw it unclamped. *Fix:* clamp in one place.

**C17. Smaller gaps. Severity: low.** `audio_id` is skipped on a shared analysis hit;
`song_from_analysis` drops the rhythm, vocal and tone arrays; `best_seam` can need about 100
renders. *Fix:* a to-do.

## 4. Device findings (D1 to D20)

**D1. The live fallback misses its start while it waits for a clip. Severity: high.**
`accountSeams.ts:171-186`, `renderedPlan.ts:23-32`. The mix can stall at a seam. *Fix:* start the
fallback early enough that it is never late.

**D2. Failed clips are cached and reused forever. Severity: medium.** `deviceStudio.ts:355`. One
bad render is kept for good. *Fix:* do not cache a failure, or expire it.

**D3. A near miss beats a passing cut. Severity: medium.** `seamMaker.ts:338`, the same bug as C2.
*Fix:* as C2.

**D4. The device audit never gets vocal spans. Severity: medium.** `deviceStudio.ts:365`,
`scriptJson.ts:159`. The audit cannot tell who is singing. *Fix:* take singing spans from the
vocal stem.

**D5. Stems are split but never used. Severity: medium.** Each transition splits about 105 s of
audio and holds about 74 MB, and renders do not use the result. *Fix:* serve stem refs to the
renderer.

**D6. The device key differs from the cloud key. Severity: medium.** `song.ts:160`,
`songKey.ts:20`. The device uses plain Krumhansl with a fixed confidence; Python falls back to a
different method (EDMA). *Fix:* port EDMA and bump `factsVersion`.

**D7. Unknown script fields are ignored. Severity: medium.** `scriptJson.ts:150`. A stale bundle
drops effects without saying so. *Fix:* refuse unknown part keys and unknown required effects.

**D8. The device's own choice re-analyses slices instead of using the facts. Severity: low.**
`seamProvider.ts:447`. *Fix:* use the measured facts.

**D9. Up to about 180 MB of clip audio is kept on phones. Severity: high on phones.** *Fix:* hold
fewer clips with audio (the plan names 16 clips).

**D10. No render speed calibration, and true-peak is computed twice. Severity: low.** *Fix:*
calibrate render speed as `stems/gate.ts` does, and share one true-peak envelope between the
limiter and the audit.

**D11. The double_drop downgrade is unrecorded. Severity: low.** Live play uses bass_swap_blend and
nothing says so. *Fix:* record it.

**D12. The live vinyl_brake and loop_roll are impostors. Severity: medium.** What plays live is not
what rendering makes. *Fix:* play the rendered clip, or make the live move honest.

**D13. No `avoid_moves` is sent. Severity: low.** The device does not tell the planner which moves
to avoid. *Fix:* send it.

**D14. Songs that are not 4/4 lose their rendered clips. Severity: medium.** *Fix:* keep clips for
non-4/4 songs.

**D15. Comments contradict the code. Severity: low.** *Fix:* make the comments true.

**D16. WSOLA is used in renders. Severity: medium.** WSOLA collapses on drums (see
[dj-craft-2.md](dj-craft-2.md), section 9). *Fix:* use the new Signalsmith stretch behind a flag,
if its goldens and audits pass.

**D17. The live EQ differs from the rendered EQ. Severity: medium.** What is heard live is not what
the render makes. *Fix:* make the two agree.

**D18. Golden gaps. Severity: low.** No golden covers vinyl, loop roll, drop swap, the high-pass
cut, double drop, loop room, the tempo bridge or the 48 kHz path. *Fix:* add goldens.

**D19. The privacy notice should name what leaves the device. Severity: high (legal).** The notice
should mention the chroma, MFCC and drum-pattern facts and the clip hashes, and say that audio
never leaves. *Fix:* a to-do.

**D20. The Spleeter 16 kHz model may leave the top bins unhandled. Severity: low.** The audit marks
this as a question. *Fix:* check and handle bins above 16.5 kHz.

## 5. Where each finding is fixed

"Foundation" is the lead's first commit on `feat/dj-craft`. "L1" to "L6" are the six craft lanes.
"Wave 2" is two agents started after the lanes that own the same files have merged. "To-do" means
a docs/todo item, not this PR.

| Finding | Fixed in | Note |
|---|---|---|
| C1 | Wave 2 (cloud) | reject a start before the previous ends |
| C2 | Wave 2 (cloud) | with D3 |
| C3 | Foundation, then wave 2 (cloud) | ledger API first, plumbing second |
| C4 | Wave 2 (cloud) | |
| C5 | L1 | |
| C6 | Foundation | |
| C7 | Foundation | also: do not charge re-renders caused by a version bump (wave 2 cloud) |
| C8 | L1 | |
| C9 | L1 and wave 2 (cloud) | L1: stem cache key; wave 2: render budget and weights |
| C10 | L2 | |
| C11 | L5 | |
| C12 | L4 | clip-limiter step; the -14 LUFS raise is a to-do (T-20261203-cbe9) |
| C13 | Already decided | T-20261125-9e2e (done); confidence in T-20261201-255e |
| C14 | L6 | |
| C15 | To-do | T-20261203-562f |
| C16 | Wave 2 (cloud) | |
| C17 | To-do | T-20261203-2e7b |
| D1 | Wave 2 (device) | |
| D2 | Wave 2 (device) | |
| D3 | Wave 2 (cloud) | with C2, both engines |
| D4 | L1 | |
| D5 | L1 | |
| D6 | L5 | |
| D7 | Foundation | |
| D8 | Wave 2 (device) | |
| D9 | Wave 2 (device) | |
| D10 | L3 and wave 2 (device) | L3: shared true-peak envelope; wave 2: render speed calibration |
| D11 | Wave 2 (device) | |
| D12 | Wave 2 (device) | |
| D13 | Wave 2 (device) | |
| D14 | Wave 2 (device) | |
| D15 | Wave 2 (device) | |
| D16 | Wave 2 (device) | behind `render.device_stretch` |
| D17 | Wave 2 (device) | |
| D18 | Partly L6 | L6 adds the missing vinyl-brake golden; the other cases are not assigned in the plan |
| D19 | To-do | T-20261203-0cc0 |
| D20 | Wave 2 (device) | |

Other to-do items from the plan: song edits in the Desktop app (T-20261203-0f79), and any wave 2
item that does not finish.
