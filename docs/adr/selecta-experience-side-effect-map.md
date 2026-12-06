# Selecta - persisted state and API side-effect map (EX-0114-04)

This is the second half of the experience-first preservation map. [selecta-experience-feature-parity.md](selecta-experience-feature-parity.md) maps capabilities and [mp-0272-surface-inventory.json](mp-0272-surface-inventory.json) lists every route, tab, overlay and flagged surface. This file lists what those surfaces leave behind: every key the site keeps in the browser and every request that changes something on the server, each with the experience owner from [Preserved capability ownership](selecta-experience-acceptance.md#preserved-capability-ownership) who must keep it working through a redesign.

**Kept in sync by** `tests/test_ex_0114_side_effect_map.py`: it reads every `localStorage`/`sessionStorage` key in `web/src` and every POST, PUT, PATCH and DELETE route in `src/selecta`, and fails when one is missing here or when a row here no longer exists in the code. Adding, renaming or removing a key or a mutating route therefore means updating this map in the same change, and saying in the PR how old data and old callers are carried over.

**Rule for a redesign:** a key or route may move to a new owner, but it may not silently stop being read or called. A redesign that drops one must say what happens to what is already stored, or to the client still calling it, and the owner signs that off.

**Owner sign-off:** Needs a person: the owner reviews this map against one exact SHA and signs it off as the old/new preservation record.

## Persisted browser state

Keys ending in `<...>` are prefixes: one key per workspace, conversation, room, study or Studio grid.

| Key | Storage | Written by | Holds | Owner |
|---|---|---|---|---|
| `selecta.dsp.calibration.` | local | `web/src/cloud/deviceMusicPlayer.ts` | This device's worker-analysis calibration (one entry per device identity), re-measured when missing or 30 days old | Listen |
| `selecta.dsp.stems.model` | local | `web/src/dsp/stems/model.ts` | Which stem splitter file this browser downloaded and checked (implementation, checksum, size, when), so a ready splitter is not downloaded again; removed when the member removes the splitter | This device |
| `selecta.dsp.stems.crashGuard` | local | `web/src/dsp/stems/gate.ts` | Written just before a stem split runs and removed after, so a page that loads with it still present knows the last split stopped the page | This device |
| `selecta.dsp.stems.crashTripped` | local | `web/src/dsp/stems/gate.ts` | That a stem split stopped the page here, so stems stay off on this device until the member chooses to try again | This device |
| `selecta.dsp.stems.deviceId` | local | `web/src/dsp/stems/deviceGate.ts` | A random identity for this browser (`stems-` and a UUID), so the stem benchmark and the stem gate are kept per device; it names no person and is never sent | This device |
| `selecta.render.speed.<renderer>` | local | `web/src/dsp/render/speedGate.ts` | How long this device took to render a transition, per renderer (the last 8 takes and when), so made-ahead transitions turn off on a device too slow to have them ready in time; re-measured after 30 days | This device |
| `selecta.dsp.stems.calibration.` | local | `web/src/dsp/stems/gate.ts` | This device's stem-splitting benchmark (one entry per device identity), re-measured when missing or 30 days old | This device |
| `selecta.dsp.beats.model` | local | `web/src/dsp/analysis/beatThis/model.ts` | Which neural beat tracker file this browser downloaded and checked (checksum and size), so a ready file is not downloaded again | This device |
| `selecta.dsp.beats.calibration` | local | `web/src/dsp/analysis/beatThis/gate.ts` | This device's beat tracker benchmark (work per second of audio, which file, when), re-measured when missing or 30 days old | This device |
| `selecta.dsp.beats.failure` | local | `web/src/dsp/analysis/beatThis/gate.ts` | When the neural beat tracker last failed to download or run here, so it is not tried again for a day | This device |
| `selecta.checkout.planBefore` | session | `web/src/cloud/checkout.ts` | The plan this tab held when it left for Stripe checkout, so the return can tell a real upgrade from an old address; removed once the return is handled | Account |
| `selecta.install.moments` | local | `web/src/cloud/installMoments.ts` | Which install offers (after an import, a first play, hosting a room) this device has shown or been told Not now, and the first visit, so an offer is not repeated | This device |
| `selecta.guest.kept.v1` | local | `web/src/guest/social/keeps.ts` | The songs a guest kept with a heart, by room (title, artist, when), on their own phone only; at most 200 songs a room and 20 rooms, dropped after 90 days | Requests (guest rooms) |
| `selecta.data-saver` | local | `web/src/cloud/dataSaver.ts` | The member's Data saver choice on this device, always or never (no entry means automatic: compressed copies on a phone plan or a slow connection, lossless on Wi-Fi; `cloud.data_saver`) | Settings |
| `selecta.restore-device` | local | `web/src/cloud/RestoreCloudLibrary.tsx` | This browser's id in the account's list of songs to save to this device, so a run it stopped part way takes back at once the songs it held | Cloud library |
| `selecta.persist.asked` | local | `web/src/cloud/persistence.ts` | That the one storage-persistence ask after the first import has been made, so no browser re-asks on every import | Cloud storage card |
| `selecta.` | local | `web/src/cloud/deviceData.ts` | A clearing prefix, not a key: Clear everything in this browser removes every `selecta.`-prefixed entry | Cloud device data |
| `selecta.prefs` | local | `web/src/state/prefs.ts` | Theme, motion, density, rail and library layout choices | Shared foundation |
| `selecta.notices.hidden` | local | `web/src/cloud/BillingStanding.tsx` | Numbers standing for the billing notices dismissed in this browser (one-way fingerprints, at most 20), so a dismissed notice stays hidden and a new one shows (`billing.standing`) | Cloud billing |
| `selecta.reloadedForUpdate` | session | `web/src/ui/staleBuild.tsx` | That this tab already reloaded once for a new build, so a page that still will not open offers support instead of a reload loop | Shared foundation |
| `selecta.workspaceNameOffered` | local | `web/src/cloud/WorkspaceNameOffer.tsx` | That the one offer to rename the starting "Personal" workspace was answered or dismissed in this browser | Cloud account |
| `selecta.sound` | local | `web/src/player.ts` | Volume and mute | Listen |
| `selecta-now` | local | `web/src/lib.ts` | Where playback was, so a reload resumes without a surprise | Listen |
| `selecta.listen` | local | `web/src/views/Now.tsx` | Listen display choices (spectrum shape and the like) | Listen |
| `selecta.blendsHeard` | local | `web/src/views/firstListen.ts` | How many blends this device has ever heard to the end, so the reason for a transition sits open for the first three (`listen.why_first_blends`) and folds away after. A count, nothing about the songs | Listen |
| `selecta.firstRecapSeen` | local | `web/src/views/firstListen.ts` | That this device has shown the first-listen recap (`listen.first_recap`), so it is shown once and not after every mix. It holds a mark, nothing about what was heard | Listen |
| `selecta.setUp` | local | `web/src/App.tsx` | That first-run setup has been finished | Onboarding |
| `selecta.startedAMix` | local | `web/src/views/Setup.tsx` | That a first mix has been started | Onboarding |
| `selecta.firstHandoffSeen` | local | `web/src/views/FirstHandoff.tsx` | That the first handoff explanation has been seen, so it is not shown again | Onboarding |
| `selecta.mixLength` | local | `web/src/views/Mixes.tsx` | The last chosen mix length | Make a Mix |
| `selecta.recentDraft` | local | `web/src/views/Mix.tsx`, `web/src/views/MyMixes.tsx` | The draft last edited and its order, for the way back | My Mixes |
| `selecta.inspectorWidth` | local | `web/src/views/Mix.tsx` | Inspector width, clamped 320 to 520 px | Arrangement editor |
| `selecta.energyOverview` | local | `web/src/views/EditorStory.tsx` | Whether the energy overview is open | Arrangement editor |
| `selecta.studio.<seam>` | local | `web/src/views/Studio.tsx` | An unsaved Stem Studio grid, for exact recovery | Studio |
| `selecta.lucy.history` | local | `web/src/views/Lucy.tsx` | Whether Lucy keeps conversation history | Lucy |
| `selecta.lucy.unsent.<conversation>` | local | `web/src/lucy/unsent.ts` | A message typed but not sent | Lucy |
| `selecta.lucy.commit` | session | `web/src/views/LucyApprove.tsx` | A Lucy change waiting for approval in this tab | Lucy |
| `selecta.lucy.actions` | session | `web/src/lucy/actions.ts` | Each action card press (Accept or Undo) not yet answered, with its idempotency key and what the page already did for it, so a lost reply is sent again under the same key and nothing happens twice (`lucy.actions`) | Lucy |
| `selecta.study.<study>` | session | `web/src/views/Listening.tsx` | Progress through a blind listening study in this tab | Learning |
| `selecta-full-motion` | session | `web/src/ui/lowPower.ts` | That the low-power motion notice was dismissed in this tab | Shared foundation |
| `selecta.workspace.<user>` | local | `web/src/business/workspace.ts` | Last chosen workspace for each signed-in account, restored only for that account | Cloud workspace switcher |
| `selecta.workspace.tab` | session | `web/src/business/workspace.ts` | Workspace chosen in this tab, scoped to the signed-in account | Cloud workspace switcher |
| `selecta.device.<workspace>` | local | `web/src/devices/usePlaybackDevice.ts`, `web/src/devices/DevicesPanel.tsx` | This browser's playback device id (Cloud) | Cloud playback |
| `selecta.seams.reported.<workspace>` | local | `web/src/cloud/seamReports.ts` | The keys of transitions this device rendered and already told the account about, so each is sent once (Cloud, last 500) | Listen |
| `selecta.cloud.last-event-id` | session | `web/src/cloud/events.ts` | The last Cloud event seen, to resume the stream (Cloud) | Cloud |
| `selecta.guest.room.<code>` | local | `web/src/guest/main.ts` (through `store` in `web/src/rooms/dom.ts`) | The guest's room id for a party code (Cloud) | Requests (guest rooms) |
| `selecta.room.free.<room>` | local | `web/src/rooms/RoomPanel.tsx` | That this device has shown the host the one line saying a room is their free room (`rooms.first_free`), so it is said once and not on every visit. It holds a mark, nothing about the room (Cloud) | Requests (guest rooms) |
| `selecta.cutover-notice.<account>` | local | `web/src/cloud/migration/CutoverNotice.tsx` | That this account dismissed the hosted-media cutover notice on this browser (Cloud, ADR-0465) | Cloud |
| `selecta.media-profile.<workspace>` | local | `web/src/cloud/ConnectMusic.tsx` | The workspace's chosen media profile (local-first or hosted), so the shell draws the right home (Cloud, ADR-0463) | Cloud |
| `selecta.import.<workspace>` | local | `web/src/cloud/importSession.ts` | Whether a workspace import is in progress, so an interrupted import can be resumed safely | Cloud |
| `selecta.labs.feedback-draft` | local | `web/src/cloud/labs/DeviceMusicLabs.tsx` | Unsubmitted feedback text from the local-first labs page | Cloud |
| `selecta.survey.must_have` | local | `web/src/cloud/survey/mustHave.ts` | Per person: that they answered or declined the must-have survey for good, or that the server said it is not their time, so this browser does not ask the server again needlessly and a second tab hides its question. The server stays the authority | Cloud account |
| `selecta.survey.must_have.draft` | session | `web/src/cloud/survey/mustHave.ts` | A half-written answer to the must-have survey, for this person and this tab, so a failed send or a closed drawer loses nothing; removed once the answers are sent | Cloud account |
| `selecta.onboarding.<workspace>` | local | `web/src/cloud/onboarding/state.ts` | How far local-first Cloud onboarding got, so an interrupted step resumes (Cloud, ADR-0463) | Cloud |
| `selecta.venue.last-heard.<workspace>` | local | `web/src/cloud/venue/deps.ts` | When a person last confirmed hearing the venue check tone, shown only as history and never trusted as a current check (Cloud, ADR-0460) | Cloud |
| `selecta.venue.record.<workspace>` | local | `web/src/cloud/venue/deps.ts` | The newest capability record measured on this device, filed under its full tuple (Cloud, ADR-0460) | Cloud |
| `selecta-requests:<workspace>` | local | `web/src/cloud/deviceMusicRequests.ts` | The songs asked for under Request a song in a browser mix, and which room requests this browser has already placed, so a reload keeps the queue (Cloud, ADR-0462) | Requests |
| `selecta-requests-room:<workspace>` | local | `web/src/cloud/deviceMusicRequests.ts` | The last room request list the server answered, so Request a song still shows it while the connection is down (Cloud, `cloud.offline_shell`) | Requests |
| `selecta.account-snapshot` | local | `web/src/cloud/offlineCache.ts` | The signed-in person's last account answer (user id, when, account), so a page opened offline still knows its workspace and features; forgotten with the workspace's device data (Cloud, `cloud.offline_shell`) | Cloud |
| `selecta.cloud.verify-asked` | session | `web/src/cloud/Gate.tsx` | That the member pressed "I've verified my email", kept across the reload that follows, so a page that comes back unchanged can say the address still isn't verified (Cloud sign-in) | Cloud |
| `selecta.controller.notices.seen` | local | `web/src/devices/ControllerNotices.tsx` | The ids of the last 60 remote-control notices this browser dismissed, so a dismissed notice stays dismissed across page loads (Cloud, `devices.remote_control`) | Cloud |
| `selecta.library.keep-said` | local | `web/src/cloud/CloudLibrary.tsx` | Set once the person pressed Got it on the line saying this browser cannot keep access to their music between visits, so it is said once (Cloud, ADR-0475 R7) | Cloud |
| `selecta.places-note.<account>` | local | `web/src/cloud/PlacesNote.tsx` | That this account pressed Got it on the Library's line saying songs are kept on this device or in the cloud library, so it is not shown again in this browser (Cloud, `library.places`) | Cloud |
| `selecta.debug.auth` | session | `web/src/cloud/authTrail.ts` | The last 20 sign-in problems in this tab (when, where, the error's name, message, status and isTransient; never a token), so a false "Sign in again" can be read afterwards (Cloud sign-in) | Cloud |
| `selecta.measuring.paused` | local | `web/src/cloud/measuringControl.ts` | That the member paused measuring songs on this device (Workspace's Pause measuring, or the app's stop analysis route through the browser adapter), so a reload stays paused; removed by Carry on measuring or Clear everything in this browser (Cloud, `cloud.browser_harmonic`) | Cloud device data |
| `selecta-mix-feel:<workspace>` | local | `web/src/cloud/mixFeel.ts` | The transition feel each pair of songs in a mix was ordered with (song ids and one word), written when a mix is ordered with a feel, so the device makes those transitions in it; a pair ordered with no feel is forgotten, the oldest pairs go past 2,000, and the rest stays until the browser's site data is cleared (Cloud, `mixes.shaping.feel` with `cloud.brain` and `cloud.device_analysis`) | My Mixes |
| `selecta-mix-outbox-alias:<workspace>` | local | `web/src/cloud/outbox.ts` | Local mix ids matched to the server's once a queued create or edit lands, so later queued changes and a reloaded tab find the right mix (Cloud, `cloud.mix_outbox`) | My Mixes |
| `selecta-mix-outbox-notices:<workspace>` | local | `web/src/cloud/outbox.ts` | The last few plain notices about queued mix changes the server turned down, shown once and then removed (Cloud, `cloud.mix_outbox`) | My Mixes |
| `selecta-cloud-dev:refresh` | local | `web/src/devcloud/authkit.tsx` (development builds only, `vite.cloud-dev.config.ts`) | The local identity service's refresh token, so a reload signs back in; removed on sign-out or a failed refresh | Cloud (local dev stack) |
| `selecta.account.message` | local | `web/src/cloud/accountTabs.ts` | The last sign-in or sign-out message for this browser's other tabs, only where BroadcastChannel is missing (the storage event carries it) | Account |
| `selecta.listeningRoom` | local | `web/src/listening-room/session.ts` | The prefix of the Listening Room's keys: `selecta.listeningRoom.<workspace>.session.<id>` holds one blind comparison session as it was left (its trials, the seeded A/B deal, the answers so far and the position), and `selecta.listeningRoom.<workspace>.current` names the session this browser was last in, so a reload carries on where the listener stopped; the current pointer is removed when the listener starts afresh, while that session's answers stay under their own key (`tools.listening_room`) | Listening Room |
| `selecta.listeningRoom.volume` | local | `web/src/listening-room/ListeningRoom.tsx` | The Listening Room's playback volume on this device, so the next session starts at the same level (`tools.listening_room`) | Listening Room |
| `selecta.admin.prodNotice` | session | `web/src/admin/AdminArea.tsx` | That the staff member dismissed the production notice for this tab | Staff console |
| `selecta.debug.fingerprint` | local | set by a developer; read by `web/src/media/fingerprintLog.ts` | `1` prints each fingerprint log line to the console too | This device (developers) |
| `selecta.debug.tabs` | local | set by a developer; read by `web/src/devices/audioTab.ts` | Any value logs each step of an audio-tab hand-over to the console | This device (developers) |
| `selecta.derived.migrated.tonal.<workspace>` | local | `web/src/cloud/tonalProfiles.ts` | That this workspace's tonal profiles were copied into the device-wide derived store (ADR-0469) | This device |
| `selecta.availability.reported` | local | `web/src/media/availability.ts` | A short fingerprint of the last holdings report and when it was sent, so another tab of this browser skips an identical report within a minute (ADR-0475 F42); no song ids or names | This device |
| `selecta.once.<offer>` | local | `web/src/devices/useWhereToPlay.tsx` | `1` once a one-time offer or note (for example "Make {device} your usual speaker?") has been shown on this device, so it is never shown again (ADR-0475 B16) | This device |
| `selecta.fingerprint.bytesPerMs` | local | `web/src/media/fingerprintLog.ts` | This browser's hashing speed from its last import that read files, a number only, for the time-saved estimate | This device |
| `selecta-cloud-dev:login` | session | `web/src/devcloud/authkit.tsx` (development builds only, `vite.cloud-dev.config.ts`) | The PKCE verifier, CSRF state and return path of a sign-in in flight; removed when the code comes back | Cloud (local dev stack) |
| `selecta.upload.notify-asked` | local | `web/src/cloud/uploadPage/uploadAway.ts` | The member's answer to "tell me when the upload finishes" (`asked` or `no`), so the offer is not shown again; the browser's own notification permission is kept by the browser (Cloud, Upload music) | Library |
| `selecta.uploads.other-devices.<workspace>` | local | `web/src/cloud/cloudOnly.ts` | This device's one answer (`cloud_only` or `keep`) to "N songs on this device are now in your cloud library. Play them from your cloud library only?", so it is asked once; removed when the workspace is forgotten on this device (Cloud, `cloud.move_to_cloud`) | Library |

**Review of defaults, scope and reset (2026-12-06, T-20261124-82ff).** Every key above was read for where its default comes from, whether it belongs to the device or the account, and what resets it. Findings:

- **Scope.** Each key is a device choice or a device record, and the account-scoped ones carry the workspace, account or person in the key (`<workspace>`, `<account>`, `<user>`) or are checked against the signed-in person (`selecta.survey.must_have`, `selecta.account-snapshot`); none holds a choice the account keeps on the server, so nothing here can disagree with another device.
- **One source per default.** Each key's name and default live in one module, except `selecta.recentDraft`, which `web/src/views/Mix.tsx` and `MyMixes.tsx` each spelled out; Mix.tsx now exports it and My Mixes imports it. `selecta.inspectorWidth` is clamped where it is read (320 to 520 px), `selecta.listen` and `selecta.sound` merge what is stored over their built-in defaults, so a key from an older build reads safely.
- **Reset.** "Clear everything in this browser" (`web/src/cloud/deviceData.ts`) removes every `selecta.` key and `selecta-now`, but the dash-named `selecta-requests:`, `selecta-requests-room:` and `selecta-mix-feel:` keys, which hold songs a member asked for and the feel of their pairs, survived it and survived forgetting a workspace. Both now remove them. The mix outbox's dash-named keys are left on purpose: they go with queued changes not yet sent. Settings' Reset to defaults covers `selecta.prefs` only; the Listen display, volume, inspector width, energy overview and mix length are separate device choices it does not reset, and an unsent desktop Lucy message stays after its conversation is deleted: both filed as T-20261206-a71d.

IndexedDB databases added for interruption-safe Cloud (not localStorage keys, so not rows above): `selecta-mix-outbox` (`web/src/cloud/outbox.ts`, mix creates and edits made offline, sent on reconnect, `cloud.mix_outbox`), `selecta-media-catalogue-<workspace>` (`web/src/cloud/offlineCache.ts`, the last catalogue answer for the offline Library, `cloud.offline_shell`) and the import journal `selecta-media-journal-ws-<workspace>` (`web/src/media/importJournal.ts`, files already checked by an import, `cloud.resilient_import`).

Uploading songs from this device (`cloud.move_to_cloud`, ADR-0489): the upload queue's journal `selecta-cloud-uploads-<workspace>` (`web/src/cloud/cloudUploadJournal.ts`: each queued song's id, content hash, title, file name, size, state, upload session and parts sent, and the run's answers such as paused or mobile data allowed; never a path, a handle or audio; deleted when the workspace is forgotten on this device and by clear everything), and the `in_cloud_only` object store inside the song index `selecta-media-ws-<workspace>` (`web/src/media/store.ts`, version 2: for each song this device plays from the cloud library only, its whole index row with its file handle and its watched-folder places, so folder checks skip its unchanged file and "Play from this device again" puts it back; never sent anywhere, and kept with the index across sign-out as ADR-0469 keeps device data). The queue's tabs talk over the BroadcastChannel `selecta-cloud-uploads:<workspace>` and hold the Web Lock of the same name; nothing there is stored.

## API side effects

Every route that changes something. GET routes only read and are not listed. Paths are as declared in the Python file named in each heading.

### Mix editing (`src/selecta/routes/edit.py`) - Arrangement editor

| Route | Side effect |
|---|---|
| `POST /api/mix/{position}/leave-later` | Moves a song's way out later after a seek or return |
| `POST /api/mix/pair` | Inserts two songs and their transition at once (idempotent with `x-operation-id`) |
| `POST /api/mix/songs` | Adds a song |
| `DELETE /api/mix/songs/{position}` | Removes a song (guarded by `x-mix-order`) |
| `POST /api/mix/move` | Moves a song |
| `POST /api/mix/{position}/lock` | Locks or unlocks a song |
| `POST /api/mix/{position}/swap` | Replaces the song at a place |
| `POST /api/mix/{position}/seam` | Changes a transition's settings and re-renders it |
| `POST /api/mix/{position}/render` | Renders one transition now |
| `POST /api/mix/render` | Queues every unfinished transition |
| `POST /api/mix/export` | Starts the older one-shot export (Export) |
| `POST /api/seams` | Renders a transition audition between two songs (Discovery) |
| `POST /api/seams/{key}/rate` | Saves a Good/Bad rating for one exact render key (Discovery, learning); in Cloud, into the account's seam record and verdict log (ADR-0479) |

### Mixes and drafts (`src/selecta/routes/mixes.py`) - My Mixes, Make a Mix

| Route | Side effect |
|---|---|
| `POST /api/playback/skip` | Records how much of a skipped song was heard (Listen, learning) |
| `POST /api/drafts` | Creates a draft; in Cloud (`cloud.account_mixes`) the mix and draft routes change the account's own tables the same way (ADR-0479) |
| `POST /api/drafts/restore` | Restores a deleted draft (Undo) |
| `POST /api/drafts/{draft}/name` | Renames a draft |
| `POST /api/drafts/{draft}/duplicate` | Copies a draft |
| `DELETE /api/drafts/{draft}` | Deletes a draft (restorable) |
| `POST /api/drafts/{draft}/play` | Swaps a draft in as the current mix |
| `POST /api/drafts/{draft}/line` | Puts a draft in the render line |
| `DELETE /api/drafts/{draft}/line` | Takes a draft out of the render line |
| `POST /api/drafts/{draft}/line/move` | Reorders the render line |
| `POST /api/vibes/{key}/build` | Builds a mix from a suggestion (Make a Mix) |
| `POST /api/mix/build` | Builds a mix from shaped choices (Make a Mix) |
| `POST /api/mix/undo` | Undoes the last mix change in its scope |
| `POST /api/mix/clear` | Empties the mix (guarded by `x-mix-order`) |

### Studio and discovery (`src/selecta/routes/discover.py`) - Studio, Discovery, Learning

| Route | Side effect |
|---|---|
| `POST /api/discoveries/{discovery_id}/hear` | Renders a harmonic audition clip |
| `POST /api/mix/{position}/studio` | Separates both songs' stems for a seam |
| `POST /api/mix/{position}/studio/tune` | Arranges or fine-tunes a Studio grid |
| `POST /api/mix/{position}/studio/use` | Renders the chosen grid and makes it the seam |
| `POST /api/discoveries/{discovery_id}/review` | Saves a verdict on a harmonic match |
| `POST /api/discoveries/sweep` | Cloud account: compares named songs' stored facts and saves the harmonic links found (`cloud_brain/discovery_routes.py`) |
| `POST /api/listening/{trial}/response` | Saves a blind study answer (Learning) |

### Library (`src/selecta/routes/library.py`) - Library, Workspace

| Route | Side effect |
|---|---|
| `POST /api/scan` | Reads a music folder into the library |
| `POST /api/scan/cancel` | Stops a folder read; what is in stays |
| `POST /api/library/lyrics/again` | Starts an interrupted lyric lookup again (`library.scan_resume`); with durable jobs it queues at most one more |
| `POST /api/library/check` | Checks the library for moved or changed files now |
| `POST /api/analysis/start` | Starts analysis |
| `POST /api/analysis/stop` | Pauses analysis |
| `POST /api/songs/{song_id}/priority` | Moves a song up the analysis queue |
| `POST /api/songs/{song_id}/never` | Marks a song Never play (or lifts it) |
| `POST /api/library/batch` | Applies one change to exactly identified songs, atomically |
| `POST /api/songs/{song_id}/correct` | Saves a correction; the detected value is kept for undo |
| `POST /api/songs/{song_id}/analyse` | Analyses one song now |

### Requests (`src/selecta/routes/song_requests.py`) - Requests

| Route | Side effect |
|---|---|
| `POST /api/requests/consider` | Plans pending requests into the mix |
| `POST /api/requests/{request_id}/bridges` | Searches for bridge songs (no mix change); for a Cloud account over its stored song facts, nothing stored (`cloud_brain/bridge_routes.py`) |
| `POST /api/requests/{request_id}/bridge` | Records consent to a bridge song |
| `POST /api/requests/{request_id}/hear` | Renders the route so it can be heard first |
| `POST /api/requests/{request_id}/add` | Forces a request in without a clean route |
| `POST /api/requests/insert` | Joins a ready request into the mix |
| `POST /api/requests` | Asks for a song |
| `DELETE /api/requests/{request_id}` | Cancels a request |

### Exports (`src/selecta/routes/exports.py`) - Export

| Route | Side effect |
|---|---|
| `POST /api/exports/jobs` | Starts a frozen export job (idempotent with `x-operation-id`) |
| `DELETE /api/exports/jobs/{job_id}` | Cancels a waiting export |
| `POST /api/exports/jobs/{job_id}/again` | Starts an interrupted export again, once, as a new job from its frozen songs and transitions (`library.scan_resume`); with durable jobs nothing is started |

### Workspace and setup (`src/selecta/routes/system.py`) - Workspace, Onboarding, Listen

| Route | Side effect |
|---|---|
| `POST /api/storage` | Changes the storage budget for renders and stems |
| `POST /api/backup/preview` | Lists what a local backup would hold |
| `POST /api/backup/stage` | Writes a local backup archive |
| `POST /api/folders/relink/preview` | Shows what relinking a moved folder would change |
| `POST /api/folders/relink` | Points songs at their moved folder |
| `POST /api/folders/stop-watching` | Stops watching a folder; nothing is deleted |
| `POST /api/steer` | Steers the live mix (Listen DJ controls) |
| `POST /api/plan` | Builds a new mix (older entry point to `POST /api/mix/build`) (Listen) |

### Lucy (`src/selecta/routes/lucy.py`) - Lucy

| Route | Side effect |
|---|---|
| `PUT /api/lucy/settings` | Saves Lucy's provider and consent settings |
| `POST /api/lucy/conversations` | Starts a conversation |
| `PATCH /api/lucy/conversations/{conversation}` | Renames or archives a conversation |
| `DELETE /api/lucy/conversations/{conversation}` | Deletes a conversation |
| `POST /api/lucy/conversations/{conversation}/branch` | Branches a conversation |
| `POST /api/lucy/conversations/{conversation}/turns` | Sends a message (may call the chosen AI provider) |
| `POST /api/lucy/conversations/{conversation}/stop` | Stops a reply |
| `POST /api/lucy/conversations/{conversation}/retry` | Retries a reply |
| `POST /api/lucy/proposals/{proposal}/current` | Makes a proposal the current one |
| `POST /api/lucy/revisions/{revision}/edit` | Edits a mix revision |
| `POST /api/lucy/revisions/{revision}/rules/{rule}/remove` | Removes a rule from a revision |
| `POST /api/lucy/revisions/{revision}/restore` | Restores an older revision |
| `POST /api/lucy/revisions/{revision}/branch` | Branches a revision |
| `POST /api/lucy/approvals` | Approves a proposed change |
| `POST /api/lucy/commits` | Applies an approved change to a mix |
| `POST /api/lucy/permissions/{permission}` | Grants or refuses a permission |
| `POST /api/lucy/memory` | Adds a remembered fact |
| `PATCH /api/lucy/memory/{fact}` | Edits a remembered fact |
| `DELETE /api/lucy/memory/{fact}` | Forgets a fact |
| `POST /api/lucy/memory/clear` | Forgets every fact |
| `POST /api/lucy/hooks` | Starts a contextual Lucy action from an inline page hook |
| `POST /api/listening/events` | Records listening events for Lucy's memory |

### Cloud account and identity (`src/selecta/api_cloud.py`, `src/selecta/identity/routes.py`, `src/selecta/lucy/cloud_settings.py`, `src/selecta/billing/api.py`) - Cloud

| Route | Side effect |
|---|---|
| `PUT /api/account/labs/{flag_id}` | Turns a Labs feature on or off for the account |
| `POST /api/account/labs/local-first/join` | Adds the member's user id to the Labs cohort rule on `cloud.local_first` (a new rule version), only if that really turns browser-first Cloud on |
| `POST /api/account/labs/local-first/leave` | Removes the member's user id from the Labs cohort rule on `cloud.local_first` (a new rule version when it changed) |
| `POST /api/account/labs/local-first/feedback` | Records the member's Labs feedback as a `labs.local_first.feedback` audit event |
| `POST /api/onboarding/complete` | Marks Cloud onboarding done |
| `POST /api/account/sign-out-everywhere` | Revokes every session |
| `POST /api/account/verification-email` | Asks WorkOS to send the verification email again, from the verify-email gate; one a minute and five an hour per person, counted in `rate_buckets` under a hash of the user id, rows deleted after an hour (`cloud.verify_email_resend`) |
| `POST /api/account/problem-report` | One log line with the reference a broken page showed, and a count by kind; nothing stored |
| `PUT /api/account/workspace-name` | Renames the personal workspace (owner only); offered once on Workspace (`account.workspace_name`) |
| `POST /api/account/survey` | Keeps the member's answers to the must-have survey, with the plan they are on; sent again, the first answers stay (`account.must_have_survey`) |
| `POST /api/account/survey/dismiss` | Counts one "Not now" for the must-have survey; a second, two weeks or more later, ends the asking |
| `PUT /api/account/music-storage` | Switches the workspace music storage mode between device and cloud, starting a migration if needed |
| `POST /api/account/music-storage/migration/lease` | Claims or renews a lease to run an active storage-mode migration |
| `POST /api/account/music-storage/migration/item` | Records progress for one song transferred during a storage-mode migration |
| `POST /api/mix/render-review/ack` | Acknowledges a completed cloud mix render review notice |
| `DELETE /api/account` | Hides the account and queues its deletion |
| `POST /api/webhooks/workos` | Stores and acts on a WorkOS event once |
| `POST /api/admin/session` | Starts a privileged admin session |
| `PUT /api/account/lucy` | Saves Cloud Lucy settings |
| `PUT /api/lucy-cloud/settings` | Saves the person's Cloud Lucy choices (on/off, phases, sharing), the same store as `PUT /api/account/lucy` |
| `POST /api/lucy-cloud/conversations` | Starts a Lucy conversation for this person in this workspace |
| `PATCH /api/lucy-cloud/conversations/{conversation}` | Renames or archives one of this person's Lucy conversations |
| `DELETE /api/lucy-cloud/conversations/{conversation}` | Deletes a Lucy conversation, its messages, events and proposals; mixes saved from it stay |
| `POST /api/lucy-cloud/conversations/{conversation}/turns` | Stores the person's message, admits a turn through the AI gateway (counts a Lucy turn, takes the run slot, reserves its cost) and starts Lucy's answer |
| `POST /api/lucy-cloud/conversations/{conversation}/retry` | Sends an earlier message again as a new turn (counted like any turn) |
| `POST /api/lucy-cloud/conversations/{conversation}/stop` | Stops Lucy's running answer; the stopped turn is given back |
| `POST /api/lucy-cloud/revisions/{revision}/edit` | Removes or moves a song in Lucy's proposal as a new proposal revision; no mix changes |
| `POST /api/lucy-cloud/proposals/{proposal}/current` | Makes an earlier proposal revision the current one; no mix changes |
| `POST /api/lucy-cloud/approvals` | Checks a proposal can be saved and returns a short-lived approval; nothing is saved |
| `POST /api/lucy-cloud/commits` | Saves an approved proposal as the next recipe revision (or a new recipe), once per idempotency key; Save and play also makes it the account's current mix and publishes `mix.current` |
| `POST /api/lucy-cloud/messages/{message}/rating` | Keeps the person's thumbs up or down on one of Lucy's answers, for Lucy's evaluation; the latest press wins |
| `POST /api/lucy-cloud/hooks` | Starts a contextual Cloud Lucy action from an inline page hook |
| `POST /api/lucy-cloud/plans/{plan}/rerun` | Re-runs a saved Cloud Lucy plan card without calling the model |
| `POST /api/lucy-cloud/actions/{action}/accept` | Runs one of Lucy's action cards the person accepted (flag `lucy.actions`): claims the card once per idempotency key, resumes the waiting step, which re-checks and makes its change, and tells every open device's card (`action.updated`) |
| `POST /api/lucy-cloud/actions/{action}/decline` | Marks an action card declined ("Not now") and records the decision; nothing runs |
| `POST /api/lucy-cloud/actions/{action}/undo` | Runs an applied action's inverse while it can still be undone, once per idempotency key, and marks the card undone |
| `POST /api/lucy-cloud/actions/{action}/done` | Records on its card how an action the page carried out went (applied or failed) |
| `POST /api/account/connection-report` | Records browser connection-outage telemetry episodes for the workspace |
| `POST /api/csp-report` | Counts a browser's Content-Security-Policy report from the site's own pages on a metric (flag `cloud.csp_reports`); nothing is stored |
| `PUT /api/billing/storage-addon` | Adds or updates a Cloud Storage add-on pack on a hosted subscription |
| `DELETE /api/billing/storage-addon` | Removes a Cloud Storage add-on pack from a hosted subscription |
| `POST /api/billing/party-pass/checkout` | Starts a Stripe checkout session for a one-off Party Night Pass |
| `POST /api/guest/rooms/{room_id}/vibe` | Records a guest vibe pulse reaction in an active room |
| `POST /api/room-presets` | Saves a host room preset for the workspace |
| `DELETE /api/room-presets/{preset_id}` | Deletes a saved host room preset |
| `POST /api/harmonic-matches/sweep` | Runs a harmonic chord-match sweep across measured songs |
| `POST /api/harmonic-matches/{discovery_id}/hear` | Records a member's Yes/No audition verdict on a harmonic match |
| `POST /api/hosted/songs/ready` | Marks hosted song assets ready after cloud upload verification |
| `POST /api/uploads/checks` | Enqueues or records upload verification checks for a batch |
| `POST /api/uploads/clear` | Cancels up to fifty unfinished uploads of the workspace together (storage.clear_uploads_together) |
| `PUT /api/taste/favourites/{song_id}` | Marks a song as a favourite in the workspace taste graph |
| `DELETE /api/taste/favourites/{song_id}` | Removes a song from workspace favourites |
| `POST /api/taste/listening-events` | Records playback completion and skip events in the workspace taste graph |
| `POST /api/taste/memory` | Adds a workspace house rule to Lucy's taste memory |
| `DELETE /api/taste/memory/{memory_id}` | Forgets a workspace house rule from Lucy's taste memory |
| `PUT /api/taste/settings` | Saves workspace taste learning preferences |
| `POST /api/billing/checkout` | Opens a Stripe checkout |
| `POST /api/billing/portal` | Opens the Stripe billing portal |
| `POST /api/billing/lucy-packs/checkout` | Opens a Stripe checkout for a pack of extra Lucy usage, after the member accepts its terms; the pack is credited later by the Stripe webhook, never here |
| `POST /api/billing/lucy-packs/confirm` | Records the member's yes to using extra Lucy usage this week |
| `POST /api/webhooks/stripe` | Applies a Stripe billing event |

### Cloud playback and storage (`src/selecta/playback/api.py`, `src/selecta/storage/api.py`, `src/selecta/storage/playback_api.py`, `src/selecta/routes/cloud_assets.py`, `src/selecta/routes/cloud_proxy.py`) - Cloud playback

| Route | Side effect |
|---|---|
| `POST /api/devices` | Registers this browser as a playback device |
| `PATCH /api/devices/{device_id}` | Renames a device |
| `POST /api/devices/{device_id}/sign-out` | Signs a device out |
| `POST /api/playback/heartbeat` | Keeps this device's playback lease |
| `POST /api/playback/take-over` | Moves playback to this device |
| `POST /api/playback/reconnect` | Reclaims playback after a drop |
| `POST /api/playback/commands` | Sends a transport command to the playing device |
| `POST /api/playback/commands/{command_id}/ack` | Records that the playing device received a command, never that it was audible (ADR-0461) |
| `POST /api/playback/start-asks` | Asks another of the member's own signed-in devices to become the speaker and start; publishes the ask on the workspace event stream, stores nothing (ADR-0475 R2) |
| `PUT /api/devices/default-speaker` | Sets or clears which of the member's own signed-in devices is the account's default speaker; one per workspace, cleared when that device signs out (ADR-0475) |
| `POST /api/playback/start-asks/{ask_id}/answer` | The asked device says what it did (starting, needs music, needs a press, no mix, declined); publishes the answer, stores nothing |
| `POST /api/zones/{zone_id}/playback/heartbeat` | Updates a zone's active device lease and accepted playback position |
| `POST /api/zones/{zone_id}/playback/take-over` | Transfers the zone playback lease to this device |
| `POST /api/zones/{zone_id}/playback/reconnect` | Reclaims or reports the zone playback lease after a device reconnects |
| `POST /api/zones/{zone_id}/playback/commands` | Sends a fenced transport command to the zone's active device |
| `POST /api/zones/{zone_id}/playback/commands/{command_id}/ack` | Records delivery acknowledgement for a zone command, never that it was audible |
| `POST /api/zones/{zone_id}/playback/hand-back` | Hands zone playback back and records the current position |
| `POST /api/uploads/plan` | Plans an upload |
| `POST /api/uploads/preview` | Nothing: a dry run of an upload batch that says what each file would do against the plan's limits and the storage left; creates and reserves nothing (`storage.upload_identity`) |
| `POST /api/uploads/rights` | Records that this workspace confirmed the current upload rights statement: its version, the hash of its words, who and when, once per wording; a business workspace is refused (`cloud.move_to_cloud`, ADR-0489) |
| `POST /api/uploads/{session_id}/parts` | Signs upload parts |
| `POST /api/uploads/{session_id}/complete` | Finishes an upload |
| `DELETE /api/uploads/{session_id}` | Cancels an upload |
| `POST /api/storage/derived-playback-url` | Signs a playback URL |
| `DELETE /api/assets/{asset_id}` | Deletes an uploaded asset: hidden at once (a song tombstone); after the 30-day window maintenance erases its original and every derived file made from its bytes alone (analysis, playback file, transition clips under `w/{workspace}/{kind}/{hash}/`) and their artifact rows, unless another live upload has the same bytes; exports stay until their plan retention |
| `POST /api/assets/remove` | Removes up to 200 songs from the cloud library (`library.places`): every upload that is a cloud copy of each named catalogue song (its own hash or an older one) is deleted as `DELETE /api/assets/{asset_id}` deletes it, the bytes go back to storage in one recount, and one `asset.removed` event tells the account's open pages; files on the member's devices and the catalogue songs themselves are untouched |
| `POST /api/assets/{asset_id}/playback-proxy` | Asks for a playback proxy to be made |

### Hosted processing (`src/selecta/routes/hosted_render.py`) - `cloud.hosted_render`

Each makes worker jobs only for the caller's own workspace; nothing is stored in the browser. Jobs are idempotent by input hash, so repeating a call never duplicates work.

| Route | Side effect |
|---|---|
| `POST /api/hosted/songs/prepare` | Queues `analyse.song` for stored songs with no analysis, replaces a job that can never finish (no declared output, cancelled, evicted, or failed on our side up to 3 times) by cancelling it and queueing a fresh one in one transaction, and, with `retry`, renews failed ones. A song's first analysis takes one of the plan's daily analyses (`allowance_counters` kind `analysis_song`, and a `usage_ledger` entry `hosted-analysis:<asset>` so it never pays again); given back when no new job was made; a song over 30 minutes gets no job (`hosted_caps`, `hosted_limits`) |
| `POST /api/hosted/songs/{asset_id}/retry` | For one of the caller's own songs: cancels its failed or stuck `analyse.song` job and queues a fresh one (never two live jobs) |
| `POST /api/hosted/mixes/plan` | None stored: reads analyses and returns the local planner's order and moves |
| `POST /api/hosted/mixes/render` | Queues `play.proxy` and `seam.render` jobs the mix still needs, then returns its timeline with signed links. A hand-off's first `seam.render` takes its measured seconds from the day's transition time (`allowance_counters` kind `transition_cpu_seconds`), given back when no new job was made |
| `POST /api/hosted/seams` | One hand-off between two of the caller's catalogue songs (`cloud.studio_seams`): finds each song's cloud copy, then queues what `mixes/render` queues for that pair (`analyse.song`, `play.proxy`, `seam.render`), the seam's first job taking its measured seconds from the day's transition time as `mixes/render` does, and returns the seam's state with signed links to the clip and both songs' lossless files once ready; nothing is queued for a song with no cloud copy |
| `POST /api/hosted/mixes/export` | Does what `mixes/render` does for the same order (queues any `play.proxy` or `seam.render` still missing), then, once every part is ready or failed, queues one `export.render` job naming the exact timeline played (each part's file key and SHA-256, cut and level), keyed by that timeline's hash; an export of the same timeline already stored is handed back without a new job. Writes the export under `w/{workspace}/export/{timeline hash}/` in the derived bucket. A new export takes one of the plan's exports this month (`allowance_counters`, kind `export`), given back when no new job was made (refused, or another device's press made it first); none is made while storage is over the plan's limit, nor for a mix over 4 hours (`hosted_limits`). With `cloud.one_mixer` the songs may be named by catalogue `song_id` instead: each is read as its cloud copy (`cloud_copies`, this workspace's live uploads only) and the rest is the same; a song with no copy refuses it by id, stores nothing and queues nothing, and while parts are still being made it answers `preparing` with the mix's counts |

### Covers and details from the web (`src/selecta/catalog/routes.py`) - `library.art_lookup` (ADR-0478)

Song links are per workspace (`song_catalog_links`); the lookups, releases and cover images they point at are shared reference data (`catalog_lookups`, `catalog_releases`, `catalog_recordings`, `catalog_art`). Dark in the build until the owner clears the sources' terms.

| Route | Side effect |
|---|---|
| `POST /api/catalog/art` | When the person allows lookups: links the caller's own songs to a shared lookup key, copies a finished lookup to the link, and queues `catalog.lookup` jobs for keys never asked or due again |
| `PUT /api/catalog/songs/{song_id}/choice` | Keeps the person's "Wrong cover?" choice on the caller's own song link; queues a `catalog.lookup` job to fetch a picked release's cover when it isn't stored |
| `PUT /api/catalog/settings` | Saves the person's own "Look up covers and details on the web" choice (`user_flag_preferences`, `catalog:lookups`) |
| `POST /api/admin/catalog/art/{art_id}/{command}` | Staff hide or unhide a shared cover image with a reason; audited (`legal.catalog_art.hidden` / `unhidden`) |

### Local media catalogue (`src/selecta/local_media/api.py`) - Cloud library (ADR-0458)

Metadata only: no audio leaves the member's devices. Dark in the build until `cloud.local_media` ships.

| Route | Side effect |
|---|---|
| `POST /api/local-media/songs` | Registers songs on the member's own devices in the workspace catalogue |
| `POST /api/local-media/songs/never` | Sets or clears Never play on a batch of the workspace's catalogue songs, all or none |
| `DELETE /api/local-media/songs/{song_id}` | Soft-deletes a catalogue entry |
| `POST /api/local-media/availability` | Reports which catalogue songs a device holds right now |
| `PUT /api/song-facts/{song_id}` | Saves the facts a device measured for one catalogue song (the `analysis` row and its features artifact), unless a measurement that outranks them is stored (ADR-0479) |
| `PUT /api/mix/order` | Cloud only (`cloud.account_mixes`): replaces the account's current mix, or a draft, with these catalogue songs in this order, keeping each chosen seam whose two songs stay together, after remembering it for Undo (ADR-0479) |
| `PUT /api/seams/{key}` | Keeps a transition a device rendered (its pair, option, audit verdict, implementation, clip length and hash; never audio) and that device's attestation (Cloud, ADR-0479) |
| `PUT /api/song-facts/{song_id}/correction` | Sets the member's tempo and key for a catalogue song (`song_overrides`), and with `is_music` its set-aside mark (false sets it aside, kept out of planned mixes; null clears it; a body naming only `is_music` leaves tempo and key); nothing left clears the row |
| `DELETE /api/song-facts/{song_id}/correction` | Clears the member's tempo and key correction for a catalogue song; a set-aside mark stays |
| `POST /api/planning/candidates` | None: ranks the transitions between two of the account's songs and builds their scripts; nothing is stored |
| `POST /api/planning/candidates/script` | None: builds one more ranked option's script; nothing is stored |
| `POST /api/planning/next-step` | None: the repair rule's next step for the options and attempts sent; reads and stores nothing |
| `POST /api/planning/take-step` | None: the repair rule's per-take step for the audits sent; reads and stores nothing |
| `POST /api/planning/order` | None: plans a mix's order from the account's measured songs; nothing is stored |
| `POST /api/planning/suggest` | None: ranks candidate songs for a mix slot from the account's measured songs; nothing is stored |
| `POST /api/planning/ideas` | None: the idea cards the account's measured songs support; nothing is stored |
| `POST /api/planning/edits` | None: the planner's edit of one song between its seams (flag `planner.song_edits`), as spans of its own seconds; reads one song, stores nothing |
| `POST /api/local-media/recipes` | Saves a new portable recipe (a mix over catalogue songs) as its first immutable revision |
| `POST /api/local-media/recipes/{mix_id}/revisions` | Saves the next immutable revision of a recipe, refused when made from a stale one |
| `POST /api/local-media/recipes/{mix_id}/duplicate` | Copies the latest recipe revision into a new recipe with a fresh identity |
| `DELETE /api/local-media/recipes/{mix_id}` | Deletes a recipe and its revisions from this workspace; a recipe that was the current mix stops being current, and `mix.current` is published |
| `PUT /api/local-media/current` | Sets or clears the workspace's current mix, compare-and-set against the one the device last saw; publishes `mix.current` on the workspace event stream (ADR-0475 R8) |

### Rooms (`src/selecta/rooms/api_host.py`, `src/selecta/rooms/api_guest.py`) - Requests (guest rooms)

| Route | Side effect |
|---|---|
| `POST /api/rooms` | Opens a party room |
| `PATCH /api/rooms/{room_id}/settings` | Changes room settings |
| `POST /api/rooms/{room_id}/lock` | Locks a room |
| `POST /api/rooms/{room_id}/unlock` | Unlocks a room |
| `POST /api/rooms/{room_id}/code` | Issues a new join code |
| `POST /api/rooms/{room_id}/end` | Ends a room |
| `POST /api/rooms/{room_id}/requests/{request_id}/approve` | Approves a guest request |
| `POST /api/rooms/{room_id}/requests/{request_id}/pass` | Passes on a guest request |
| `POST /api/room-requests/{request_id}/played` | Records that the host's browser mix placed an accepted room request, so the room shows it as played |
| `POST /api/room-requests/{request_id}/dismiss` | Lets an accepted room request go from the host's browser list, so the guest sees the host passed on it |
| `POST /api/room-requests/{request_id}/waiting` | Undoes `played`: a played room request of a room still open goes back to accepted, so the host can add it again; anything else is left as it is |
| `POST /api/rooms/{room_id}/guests/{guest_id}/approve` | Lets a guest in |
| `POST /api/rooms/{room_id}/guests/{guest_id}/remove` | Removes a guest |
| `POST /api/rooms/{room_id}/guests/{guest_id}/ban` | Bans a guest |
| `POST /api/rooms/{room_id}/displays` | Pairs a display |
| `DELETE /api/rooms/{room_id}/displays` | Unpairs displays |
| `POST /api/guest/join` | Joins a room as a guest |
| `POST /api/guest/rooms/{room_id}/requests` | A guest asks for a song |
| `POST /api/guest/rooms/{room_id}/requests/batch` | A guest asks for several songs at once; each is accepted or refused on its own |
| `DELETE /api/guest/rooms/{room_id}/requests/{request_id}` | A guest withdraws a request |
| `POST /api/guest/rooms/{room_id}/requests/{request_id}/vote` | A guest votes |
| `DELETE /api/guest/rooms/{room_id}/requests/{request_id}/vote` | A guest takes a vote back |
| `PUT /api/guest/rooms/{room_id}/nickname` | A guest changes nickname |
| `POST /api/guest/rooms/{room_id}/leave` | A guest leaves |
| `POST /api/guest/rooms/{room_id}/reactions` | A guest taps a reaction (love or blend) on a song the room played (ADR-0488) |
| `DELETE /api/guest/rooms/{room_id}/reactions` | A guest takes a reaction back |
| `POST /api/guest/rooms/{room_id}/rounds/{round_id}/vote` | A guest votes in the room's vote for the next song |
| `PUT /api/guest/rooms/{room_id}/requests/{request_id}/dedication` | A guest puts one of the listed dedication lines on their own request |
| `DELETE /api/guest/rooms/{room_id}/requests/{request_id}/dedication` | A guest takes the dedication off their request |
| `POST /api/rooms/{room_id}/rounds` | The host opens a vote for the next song, or asks the speaker's browser to offer songs for one |
| `POST /api/rooms/{room_id}/rounds/{round_id}/close` | Closes a vote whose time is up and keeps its result; before then changes nothing |
| `POST /api/rooms/{room_id}/rounds/{round_id}/cancel` | The host calls off a vote |
| `DELETE /api/rooms/{room_id}/requests/{request_id}/dedication` | The host takes a dedication off a request; the request stays |
| `POST /api/display/pairings` | A display pairs with a room |

### Admin console (`src/selecta/admin/routes.py`, `src/selecta/admin/routes_controls.py`) - Cloud operations

| Route | Side effect |
|---|---|
| `POST /api/admin/jobs/{job_id}/{command}` | Retries, cancels or otherwise acts on a job |
| `POST /api/admin/workers/{worker_id}/{command}` | Drains or acts on a worker |
| `POST /api/admin/hosted/jobs/retry-failed` | Retries every failed job of one type from the last 7 days, at most 500, after the console counted them (Careful, audited) |
| `POST /api/admin/hosted/jobs/expire-queued` | Proposes cancelling jobs queued longer than N hours as a delayed action (15 minutes, cancellable); when it runs it cancels at most 500 |
| `POST /api/admin/hosted/pools/{pool}/{command}` | Pauses or resumes a worker pool (its `workers.drained` control), or records a staff request the autoscaler carries out (one worker for an hour, none, or hand back) |
| `PUT /api/admin/hosted/budget` | Sets the monthly hosted processing budget the Workers page measures against (audited) |
| `POST /api/admin/accounts/{user_id}/{command}` | Suspends or acts on an account |
| `POST /api/admin/overrides` | Grants an override |
| `POST /api/admin/overrides/mass` | Grants overrides in bulk |
| `DELETE /api/admin/overrides/{override_id}` | Revokes an override |
| `POST /api/admin/security/roles` | Assigns a staff role |
| `PATCH /api/admin/audit/{event_id}` | Refused: the audit log is append-only; the attempt is audited and alerted |
| `DELETE /api/admin/audit/{event_id}` | Refused: the attempt is audited and alerted |
| `POST /api/admin/actions/{action_id}/{command}` | Approves or rejects a two-person action |
| `POST /api/admin/emergency/{control}/{command}` | Turns an emergency control on or off |
| `POST /api/admin/flags/rollback` | Rolls back a flag change |
| `POST /api/admin/session/changes` | Opens the caller's change window (the console is read-only until then) |
| `DELETE /api/admin/session/changes` | Closes the caller's change window, back to view mode |
| `PUT /api/admin/me/preferences/{key}` | Saves one of the caller's own console preferences |
| `POST /api/admin/customers/{user_id}/sign-out` | Signs a customer out everywhere (audited, with a reason) |
| `POST /api/admin/customers/{user_id}/notes` | Adds a staff note to a customer record |
| `POST /api/admin/customers/{user_id}/delete` | Proposes deleting a customer's account as a delayed two-person action |
| `POST /api/admin/customers/{user_id}/{command}` | Suspends or restores a customer's account |
| `PUT /api/admin/customers/{user_id}/storage-mode` | Sets a customer's storage mode (local-first or hosted) and refreshes flag rules |
| `PUT /api/admin/customers/{user_id}/flags/{flag_id}` | Sets one flag for one customer's account and refreshes flag rules |
| `POST /api/admin/segments` | Saves a staff segment (a list resolved to workspace ids, or a filter) in `staff_segments` |
| `POST /api/admin/segments/{segment_id}/archive` | Archives a saved staff segment; its row stays |
| `POST /api/admin/segments/{segment_id}/configure/dry-run` | Counts what switching a feature for a segment would change; writes nothing |
| `POST /api/admin/segments/{segment_id}/configure` | Proposes a delayed action that switches a feature for every account in a segment after 15 minutes |
| `PUT /api/admin/settings/{key}` | Writes a new value of one console-wide setting (`platform_settings`, a new row; older rows kept as history) |
| `POST /api/admin/settings/{key}/roll-back` | Writes an earlier value of one console-wide setting again as its newest row |
| `PUT /api/admin/customers/{user_id}/limits/{kind}` | Sets or clears one customer's own storage or allowance limit (`account_limits`), applying a storage limit at once |
| `POST /api/admin/customers/{user_id}/stripe/subscriptions/{sub_id}/cancel-at-period-end` | Sets or clears cancel at period end on the customer's Stripe subscription |
| `POST /api/admin/customers/{user_id}/stripe/subscriptions/{sub_id}/cancel-now` | Cancels the customer's Stripe subscription now |
| `POST /api/admin/customers/{user_id}/stripe/invoices/{invoice_id}/retry` | Asks Stripe to collect an open invoice again |
| `POST /api/admin/customers/{user_id}/stripe/invoices/{invoice_id}/refund` | Refunds an invoice at Stripe (idempotent by action and target) |
| `POST /api/admin/customers/{user_id}/portal-link` | Creates a Stripe billing portal link to send the customer |
| `PUT /api/admin/ai/workspaces/{workspace_id}/multiplier` | Changes a workspace's Lucy allowance factor without discarding its usage (audited, with a reason) |
| `PUT /api/admin/ai/workspaces/{workspace_id}/cutover` | Switches a workspace to the session and week Lucy allowance now, or takes the switch away (audited, ADR-0487) |
| `POST /api/admin/customers/{user_id}/sign-ins/{session_id}/revoke` | Revokes one of the customer's WorkOS sessions |
| `POST /api/admin/overrides/mass/dry-run` | Changes nothing: counts what a mass override would do (audited) |
| `POST /api/admin/staff/roles` | Assigns a staff role (raises an escalation alert); with `admin.workos_staff` on, also adds or reactivates their WorkOS staff organization membership |
| `POST /api/admin/staff/roles/{assignment_id}/revoke` | Revokes a staff role; with `admin.workos_staff` on, revoking their last role deactivates their WorkOS staff organization membership |
| `POST /api/admin/staff/workos/members` | Adds a staff member to the WorkOS staff organization (a new membership or the old one reactivated) |
| `POST /api/admin/staff/workos/members/{membership_id}/remove` | Deactivates a WorkOS staff organization membership whose person holds no staff role |
| `POST /api/admin/staff/workos/invitations` | Sends a WorkOS invitation to the staff organization |
| `POST /api/admin/staff/workos/invitations/{invitation_id}/resend` | Resends an open WorkOS staff organization invitation |
| `POST /api/admin/staff/workos/invitations/{invitation_id}/revoke` | Revokes an open WorkOS staff organization invitation |
| `POST /api/admin/staff/owners` | Proposes a new Owner as a delayed two-person action |
| `POST /api/admin/staff/sessions/{session_id}/end` | Ends a staff member's console session |
| `POST /api/admin/alerts/{alert_id}/acknowledge` | Marks a platform alert acknowledged |
| `POST /api/admin/audit-export` | Returns the audit log as CSV; the export itself is audited |
| `POST /api/admin/banners` | Publishes a status banner customers see |
| `POST /api/admin/banners/{banner_id}/end` | Ends a status banner |
| `POST /api/admin/flags/{flag_id}/impact` | Estimates a flag change's impact |
| `POST /api/admin/flags/{flag_id}/change` | Changes a flag |
| `POST /api/admin/flags/{flag_id}/preview` | Previews a flag change |
| `POST /api/admin/takedowns` | Logs a takedown notice |
| `POST /api/admin/takedowns/{notice_id}/{command}` | Acts on a takedown notice |
| `POST /api/admin/upload-restrictions/{workspace_id}/lift` | Lifts an upload restriction |

### Worker gateway (`src/selecta/work/gateway_api.py`) - Cloud operations

| Route | Side effect |
|---|---|
| `POST /internal/workers/register` | Registers a worker |
| `POST /internal/workers/refresh` | Refreshes a worker token |
| `POST /internal/workers/claim` | Claims a job attempt |
| `POST /internal/workers/attempts/{attempt_id}/outputs` | Signs output slots |
| `POST /internal/workers/attempts/{attempt_id}/heartbeat` | Keeps an attempt's lease |
| `POST /internal/workers/attempts/{attempt_id}/release` | Gives an attempt back |
| `POST /internal/workers/attempts/{attempt_id}/progress` | Reports progress |
| `POST /internal/workers/attempts/{attempt_id}/complete` | Completes an attempt |
| `POST /internal/workers/attempts/{attempt_id}/fail` | Fails an attempt |

### Business venues (`src/selecta/routes/business_hours.py`) - Venue operations

| Route | Side effect |
|---|---|
| `DELETE /api/business/venues/{venue_id}/hour-exceptions/{exception_id}` | Removes one venue-hours exception |
| `POST /api/business/venues/{venue_id}/close-now` | Closes the venue early |
| `POST /api/business/venues/{venue_id}/close-now/{override_id}/undo` | Undoes a close-now override |
| `POST /api/business/venues/{venue_id}/hour-exceptions` | Adds an opening-hours exception |
| `POST /api/business/venues/{venue_id}/stay-open-late` | Extends the current opening window |
| `PUT /api/business/venues/{venue_id}/hours` | Replaces the weekly opening hours |

### Business, Cloud mixes and venue-room mutations (ADR-0418, ADR-0441-0454)

These endpoints preserve separate Cloud, business and venue ownership. Each request still requires its feature gate, credentials and tenant scope; a route's presence here does not authorise a caller.

| Route | Side effect |
|---|---|
| `DELETE /api/business/crates/{crate_id}` | Removes a venue crate belonging to an authorised organisation |
| `DELETE /api/display/pairing` | Revokes the current display pairing |
| `DELETE /api/rooms/{room_id}/displays/{display_id}` | Removes a paired room display |
| `PATCH /api/business/venues/{venue_id}` | Updates a venue's saved details |
| `PATCH /api/business/zones/{zone_id}` | Updates a zone's saved configuration |
| `PATCH /api/zones/{zone_id}/room` | Updates a standing venue room |
| `POST /api/business/crates` | Creates a venue crate |
| `POST /api/business/orgs` | Creates a business organisation workspace |
| `POST /api/business/venues` | Creates a venue in an organisation |
| `POST /api/business/venues/{venue_id}/archive` | Archives a business venue |
| `POST /api/business/zones` | Creates a playback zone |
| `POST /api/business/zones/{zone_id}/archive` | Archives a zone |
| `POST /api/business/zones/{zone_id}/commands` | Submits a zone playback control |
| `POST /api/cloud-mixes` | Creates a Cloud mix |
| `POST /api/cloud-mixes/{mix_id}/revisions` | Creates a revision of an existing Cloud mix |
| `POST /api/venue-rooms/{code}/join` | Adds a guest to a venue room |
| `POST /api/venue-rooms/{code}/requests` | Submits a guest song request |
| `POST /api/venue-rooms/{code}/requests/{request_id}/vote` | Records a guest vote |
| `POST /api/zones/{zone_id}/requests/{request_id}/approve` | Approves a standing-room request |
| `POST /api/zones/{zone_id}/requests/{request_id}/pass` | Passes over a standing-room request |
| `POST /api/zones/{zone_id}/room/guests/{guest_id}/ban` | Bans a venue-room guest |
| `POST /api/zones/{zone_id}/room/guests/{guest_id}/remove` | Removes a venue-room guest |
| `POST /api/zones/{zone_id}/room/pause` | Pauses a standing room's requests |
| `POST /api/zones/{zone_id}/room/resume` | Resumes a standing room's requests |
| `POST /api/zones/{zone_id}/room/rotate` | Rotates a standing room's guest code |
| `POST /api/venue-rooms/{code}/reactions` | A venue-room guest taps a reaction on a song the room played (ADR-0488) |
| `DELETE /api/venue-rooms/{code}/reactions` | A venue-room guest takes a reaction back |
| `POST /api/venue-rooms/{code}/rounds/{round_id}/vote` | A venue-room guest votes for the next song |
| `PUT /api/venue-rooms/{code}/requests/{request_id}/dedication` | A venue-room guest puts a listed dedication line on their request |
| `DELETE /api/venue-rooms/{code}/requests/{request_id}/dedication` | A venue-room guest takes the dedication off their request |
| `PATCH /api/zones/{zone_id}/room/social` | Staff change a standing room's choices: which features it offers (keeps, reactions, votes, dedications, recap), vote timing, hidden dedication lines and what its screen shows |
| `POST /api/zones/{zone_id}/room/rounds` | Staff open a vote for the next song in a standing room |
| `POST /api/zones/{zone_id}/room/rounds/{round_id}/cancel` | Staff call off a standing room's vote |
| `DELETE /api/zones/{zone_id}/requests/{request_id}/dedication` | Staff take a dedication off a standing-room request |
| `POST /api/zones/{zone_id}/room/displays` | Staff pair a screen with a standing room by the code it shows |
| `DELETE /api/zones/{zone_id}/room/displays/{display_id}` | Staff unpair a standing room's screen |
| `POST /api/zones/{zone_id}/venue-network` | Registers a venue network for abuse limits |
| `PUT /api/business/crates/{crate_id}/songs` | Replaces a venue crate's song list |
| `PUT /api/business/zones/{zone_id}/cache-report` | Updates a zone kiosk's cache readiness |
| `PUT /api/business/zones/{zone_id}/programme` | Replaces a zone's scheduled programme |
| `POST /api/admin/business/pilots` | Creates a staff-authorised time-limited business pilot |

## Business integration additions

| Route | Side effect |
|---|---|
| `DELETE /api/business/content/blocklist/{entry_id}` | Removes a content blocklist entry |
| `DELETE /api/business/people/{user_id}` | Removes organisation access and revokes personal devices while preserving kiosks |
| `DELETE /api/business/zones/{zone_id}/content/overrides/{override_id}` | Ends a content-rule override |
| `DELETE /api/devices/{device_id}/kiosk` | Revokes the kiosk pairing |
| `PATCH /api/business/orgs/{org_id}` | Updates organisation details |
| `POST /api/admin/business/orgs/{org_id}/billing/credit` | Issues an audited billing credit |
| `POST /api/admin/business/orgs/{org_id}/billing/refund` | Issues an audited refund for an organisation-owned charge |
| `POST /api/admin/business/orgs/{org_id}/contracts` | Records a staff-authorised enterprise contract |
| `POST /api/admin/business/orgs/{org_id}/contracts/{contract_id}/revoke` | Revokes the named enterprise contract |
| `POST /api/admin/business/orgs/{org_id}/slo-credits/{proposal_id}/approve` | Approves an SLO credit proposal |
| `POST /api/admin/business/orgs/{org_id}/slo-credits/{proposal_id}/reject` | Rejects an SLO credit proposal |
| `POST /api/admin/business/pilots/{pilot_id}/{action}` | Extends, ends or updates a staff-managed pilot |
| `POST /api/business/billing/checkout` | Starts a business billing checkout session |
| `POST /api/business/billing/checkout/complete` | Confirms completed business checkout and persists the billing setup |
| `POST /api/business/billing/downgrade` | Schedules a lower business plan and its quantity changes |
| `POST /api/business/billing/preview` | Calculates a billing preview without charging |
| `POST /api/business/billing/stripe-webhook` | Verifies the business Stripe signature and applies the idempotent billing event |
| `POST /api/business/billing/transfers` | Creates a venue ownership-transfer proposal |
| `POST /api/business/billing/transfers/{transfer_id}/accept` | Accepts a venue transfer into the destination organisation |
| `POST /api/business/billing/transfers/{transfer_id}/cancel` | Cancels a pending venue transfer |
| `POST /api/business/billing/venues/{venue_id}/resume` | Resumes a paused venue with billing checks |
| `POST /api/business/content/blocklist` | Adds a content blocklist entry |
| `POST /api/business/content/bulk/apply` | Applies a content-edit batch with an undo record |
| `POST /api/business/content/bulk/preview` | Calculates content-edit changes without applying them |
| `POST /api/business/content/bulk/{batch_id}/undo` | Restores the values from a content-edit batch |
| `POST /api/business/content/import/apply` | Applies a validated content CSV import |
| `POST /api/business/content/import/preview` | Validates and previews a content CSV import |
| `POST /api/business/invitations` | Creates and emails a scoped organisation invitation |
| `POST /api/business/invitations/accept` | Accepts an invitation and adds its scoped membership |
| `POST /api/business/invitations/{invitation_id}/revoke` | Revokes an unaccepted invitation |
| `POST /api/business/library/copy-from-personal` | Copies selected personal assets into the organisation library without moving originals |
| `POST /api/business/library/explicit` | Updates explicit-content classifications in bulk |
| `POST /api/business/pilot-interest` | Sends a pilot enquiry to the configured sales destination |
| `POST /api/business/schedules/apply` | Applies programmes across the authorised zones |
| `POST /api/business/terms/accept` | Records acceptance of the current business terms |
| `POST /api/business/uploads/attestation` | Records the uploader rights attestation |
| `POST /api/business/venues/{venue_id}/licence/extend` | Extends the venue licence attestation |
| `POST /api/business/venues/{venue_id}/pin` | Validates the venue staff PIN with lockout enforcement |
| `POST /api/business/zone-alerts/{alert_id}/acknowledge` | Acknowledges a venue playback alert |
| `POST /api/business/zones/{zone_id}/content/overrides` | Creates a scoped content-rule override |
| `POST /api/business/zones/{zone_id}/speaker/segment-url` | Issues a scoped short-lived URL for a zone speaker segment |
| `POST /api/kiosk/health` | Records kiosk health and updates alerts |
| `POST /api/kiosk/heartbeat` | Renews the kiosk lease and reports its current position |
| `POST /api/kiosk/pair` | Binds a pairing session to an authorised zone |
| `POST /api/kiosk/pairings` | Creates a short-lived kiosk pairing session |
| `POST /api/kiosk/pin` | Validates the staff PIN and applies failed-attempt lockout |
| `POST /api/kiosk/requests/{request_id}/played` | Records a kiosk request as played |
| `POST /api/kiosk/resync` | Reconciles offline kiosk plays and commands with the zone |
| `POST /api/kiosk/segment-url` | Issues a scoped short-lived URL for a paired kiosk segment |
| `POST /api/zones/{zone_id}/requests/{request_id}/played` | Marks a zone room request played |
| `POST /dev/mail/clear` | Clears the development inbox after the same-site check |
| `PUT /api/business/always-open` | Updates always-open usage settings |
| `PUT /api/business/billing/collection-method` | Changes the billing collection method |
| `PUT /api/business/billing/po-number` | Updates the organisation purchase order reference |
| `PUT /api/business/billing/venues/{venue_id}/cost-centre` | Updates the venue invoice cost centre |
| `PUT /api/business/content/rules` | Replaces organisation content rules and invalidates future plans |
| `PUT /api/business/content/songs/{song_id}/clean-link` | Links a song to its clean edit |
| `PUT /api/business/content/songs/{song_id}/explicit` | Updates a song explicit-content classification |
| `PUT /api/business/library/songs/{song_id}/isrc` | Records the song ISRC used in licence reports |
| `PUT /api/business/orgs/{org_id}/setup` | Saves onboarding progress for the organisation |
| `PUT /api/business/play-log/retention` | Updates play-log retention |
| `PUT /api/business/seats` | Updates paid seat quantities with billing enforcement |
| `PUT /api/business/settings/mix-exports` | Changes whether business mixes may be exported |
| `PUT /api/business/venues/{venue_id}/closing-mode` | Changes the venue closing behaviour |
| `PUT /api/business/venues/{venue_id}/content/rules` | Replaces venue content rules and invalidates future plans |
| `PUT /api/business/venues/{venue_id}/licence` | Saves a venue licence attestation |
