# Lucy's actions: the server's side of the contract

The contract between the server (`feat/lucy-actions-server`) and the web card
(`feat/lucy-actions-web`) is the one in the brief: the Action JSON, the four routes, the
conversation snapshot's `actions`, the two stream events and `phases.auto_apply`. The server keeps
to it exactly. This page only adds what the server does around it, so the card can rely on it.
None of it removes or renames a field.

## Envelopes

- **Events.** Every Lucy event has the usual envelope (`id`, `v`, `type`, `conversation`,
  `turn`, `run`, `plan`, `step`, `payload`, `at`). For the two action events `type` is
  `action.proposed` or `action.updated` and `payload` is `{"action": Action}`.
- **Errors.** Refusals use FastAPI's envelope, as every Lucy route does:
  `{"detail": {"code": ..., "message": ...}}`. One exception: when the whole build has
  `lucy.actions` off, the flag guard answers before the route runs, with
  `{"detail": "...", "code": "flag_off", "flag": "lucy.actions"}` (code at the top level). With
  the flag off for one account only, the route answers 403 `{"detail": {"code": "flag_off", ...}}`.
- **Path parameter.** The routes are `/api/lucy-cloud/actions/{action}/...`; the name of the
  parameter is the server's own and does not change the URL.

## Behaviour worth knowing

- **Try again.** A `failed` action may be accepted again with a new `idempotency_key`; it then
  runs once more. A `stale` one answers 409 `stale` every time.
- **Replay.** The same `idempotency_key` again answers 200 with the action as it is now, never
  a second run. A different key on an action that is no longer waiting answers 409 `not_waiting`.
- **Undo** answers 409 `stale` with the reason in `message` when the change can't be undone any
  more (the mix moved on, or a later change replaced it). The action's `undo` then reads
  `{"available": false, "reason": ...}`, and an `action.updated` event says so.
- **Undo of a move.** `playback.moveTo` keeps the device that was playing; its Undo answers
  `applying` with `run_on_page` `{"kind": "playback.moveTo", "args": {"device_id",
  "device_name", "move": true, "undo": true}}`, and the page moves the music back as it moved
  it. `/done` with `applied` makes the action `undone`; with `failed` it stays `applied`, its
  `undo` reading `{"available": false, "reason": <the page's words>}`. With nothing playing
  elsewhere before the move, there is no Undo and `undo.reason` says why.
- **Undo of guest requests.** `room.requests` keeps each answered request and what it was
  before; its Undo puts each one back (`rooms.requesting.take_back`: a taken song leaves the
  planner, a turned-down one waits again) while the room is open and the song has not played.
  When none can be put back, Undo is refused with the reason.
- **A later mix change ends an earlier one's Undo.** When a mix action is applied, any earlier
  applied mix action's `undo` becomes `{"available": false, "reason": "A later change replaced
  this one, so it can't be undone here."}`, each with its own `action.updated`.
- **Expired.** An action waits 24 hours; after that Accept answers 409 `expired` and the action
  becomes `stale`.
- **Page-run kinds.** Only `playback.moveTo` uses `run_on_page`
  (`{"kind": "playback.moveTo", "args": {"device_id", "device_name", "move": true}}`): Accept
  answers `applying` with it, and the page asks that device to take the music over
  (`POST /api/playback/start-asks` with `move`), then reports the device's own answer through
  `/done` (waiting at most 15 seconds): `applied` when it starts or takes over, `failed` in the
  speaker picker's words when it declines, needs a tap, needs its music folder or does not
  answer. `mix.skipTo` is
  queued on the account's playback session by the server (the channel remotes use), so it has no
  `run_on_page`. `/done` on any other kind answers 409 `not_waiting`.
- **Kinds.** `room.requests` is still the action's `kind`; inside Lucy's tool its operation is
  called `requests.answer`, because `room.requests` already reads the room's requests.
- **When there are no cards.** Actions are offered only with `lucy.actions` on and the account
  mix in use (`cloud.brain` and `cloud.account_mixes`), and only while the person's proposals and
  saving are on in Lucy's settings. Otherwise the snapshot's `actions` is `[]` and no action
  event is sent.
  Without the account mix, `lucy.actions_own` (off by default) offers only the kinds that leave
  the mix alone: `songs.neverPlay`, `songs.favourite`, `room.open`, `room.end`,
  `room.requests` and `playback.moveTo` (`cloud_actions.ACCOUNT_KINDS` are the rest).
- **Read-only from the start.** The snapshot's `actions_read_only` maps each kind this member
  may not act on to the words its card shows instead of buttons (no edit rights, or saving off
  for a mix kind): the same checks, and words, as the 403 `not_allowed` and `lucy_off`
  answers, which stay the fallback. `{}` with the flag off or nothing shut.

## Additions outside the action JSON

- **Step cards.** A step that waits for the person is reported as `step.waiting`, and its card
  carries `approval`: the id of the action it became. Its title reads "Asking you: ...".
- **`mix.current`.** A change made by an accepted action carries `origin: "lucy"` and
  `keep_playing: true`; its Undo carries `origin: "undo"` and `keep_playing: true`. Every other
  `mix.current` event is exactly as before.
- **The pane's Save.** A proposal Lucy made from the account mix has `versions.target`
  "current mix" and is saved into the account mix (Save and play keeps each transition whose two
  songs still meet). Once its card was applied, the proposal reads `versions.saved: true`, so the
  pane does not offer Save twice.
