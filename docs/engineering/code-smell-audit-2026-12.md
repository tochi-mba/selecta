# Code smell audit, 6 Dec 2026

The owner asked on 6 Dec 2026 for duplicate functionality to be found across the repo, and for the smells that research reports in AI-written code to be looked for and fixed on PR #237. This page records how the scan was made, what it found, and which to-do item fixes each part. Most of this repo was written by Claude and Codex, so the studies apply directly.

## What the research says to look for

- **Duplication, above all.** Agent pull requests add functions that repeat existing ones about twice as often as people do (average max redundancy 0.29 against 0.15 in [More Code, Less Reuse](https://arxiv.org/html/2601.21276v1), MSR 2026). The repeats are often renamed copies, which plain text matching misses. GitClear's vendor data says copy-pasted lines overtook moved (refactored) lines in 2024 ([2025 report coverage](https://www.devclass.com/ai-ml/2025/02/20/ai-is-eroding-code-quality-states-new-in-depth-report/1626250), [2026 report](https://gitclear.com/the_ai_code_quality_maintainability_gap)); treat its numbers with care, since it sells the tooling. A controlled study saw new duplication smells from 23% of AI-assisted developers against 11% of others ([Echoes of AI](https://arxiv.org/pdf/2507.00788)).
- **Long methods, god classes and scattered functionality.** Agent-built projects put logic in big manager classes and split related behaviour across files without cohesion, the "modular mirage" ([AI-Generated Smells](https://arxiv.org/html/2605.02741v1), May 2026). Smell counts grow with code volume, so they are judged per file and per thousand lines.
- **Code that looks finished without proving it.** Silent fallbacks, swallowed exceptions and placeholder values share one cause: the code looks complete but never shows that it is ([a nightly scan of 75 AI files](https://dev.to/ida_zhang_cc496f24f8c03ef/i-scanned-75-ai-generated-code-files-every-night-81-had-at-least-one-issue-43co)). AI pull requests check for errors more often, so the problem is how errors are handled, not whether ([Stack Overflow, Jan 2026](https://stackoverflow.blog/2026/01/28/are-bugs-and-incidents-inevitable-with-ai-coding-agents/)).
- **Dead code, unused dependencies and debug leftovers**, from the general lists ([LogRocket](https://blog.logrocket.com/fixing-ai-generated-code/), [Augment](https://www.augmentcode.com/guides/debugging-ai-generated-code-8-failure-patterns-and-fixes)).

## How the scan was made

`tools/smell_scan.py <out_dir>` (no network, nothing installed) reads `src/selecta` and `web/src`, leaving out tests, migrations, vendored code and golden fixtures:

- Python functions hashed from their syntax tree twice: as written, and with every name, argument and string replaced, so renamed copies match too (functions of four lines and more, and six for the renamed pass).
- Token windows of 80 tokens with names and literals masked, in both languages, to find copied blocks that are not whole functions; reported as pairs of files that share windows.
- Exports in `web/src` that no other file names, split into those never used at all and those used only in their own file or only by tests; Python module functions named nowhere else in `src`, `tests`, `tools`, `scripts` or `infra`.
- Empty `catch` blocks and `.catch(() => {})` in `web/src`, and `except ...: pass` in Python, each checked for a comment that says why.
- Dependencies in `web/package.json` and `pyproject.toml` that nothing imports.
- Python functions of 150 lines or more, `print` in server code, `TODO` and `FIXME`, placeholder values, `any`, `@ts-ignore`, `noqa` and `type: ignore`.

## What it found

| Smell | Found | Decision | Item |
|---|---|---|---|
| The same "is this flag on, unknown means off" helper | 28 copies in 28 modules | one helper in `selecta.flags` | T-20261206-e698 |
| The same SQL `IN (...)` check builder `_one_of` | 18 schema modules (migrations keep their own frozen copies) | one helper in `selecta.persistence` | T-20261206-ad0a |
| Other duplicated or renamed-copy functions | 46 groups, listed below | one shared function each, or a reason they differ | T-20261206-a6ef |
| Copied blocks in the web code | 35 file pairs, listed below | shared modules where the copies mean the same thing | T-20261206-6984 |
| Web exports used nowhere | 38 | delete | T-20261206-7502 |
| Web exports used only by tests | 128 in production modules | delete with their tests, or move into the test helpers | T-20261206-7502 |
| Python functions used nowhere | 5 | delete | T-20261206-7502 |
| Empty catches in the web code with no reason given | 181 of 237 | handle it, report it, or say in one line why ignoring is right | T-20261206-c991 |
| Python `except ...: pass` | 67, every broad one already explained | none | |
| Blind `except` kept with `noqa: BLE001`, SQL built as text with `noqa: S608` | 141 and 26 | check each has its reason and that no user text reaches SQL | T-20261206-a9b6 |
| `print` in server code | `routes/system.py`, `api.py`, `analysis/pipeline.py` and others | logging | T-20261206-a9b6 |
| Functions of 150 lines or more | 10 | split where tests pin the behaviour | T-20261206-5d1e |
| Unused dependencies | none (nnAudio and OpenTelemetry are imported under other names) | none | |
| `console.log`, `TODO`, `FIXME`, `@ts-ignore` | none | none | |
| `any` in web code | 1 (`lucy/types.ts` payload) | a real type | T-20261206-6984 |
| Exports used only inside their own file | 988 | left: exporting for a test or a later reader is not a defect, and removing them is churn | |

Guards so these do not come back are part of T-20261206-6b90: a test that fails when a module defines its own flag helper or `_one_of`, and one that fails on a new empty catch with no comment.

The web half is `web/src/smellGuards.test.ts`: it fails on an empty catch in app source with no comment on its line or the line above, and on an export that no other file (app source, tests, browser specs or the web config files) names and its own file never uses.

### Duplicated Python functions

- `cloud_brain/mixes_routes.py:393` store_for; `cloud_brain/requests_routes.py:130` store_for
- `ai/schema.py:150` insert_ignore; `billing/schema.py:132` insert_ignore
- `listening.py:24` store_of; `requests.py:86` _store_of
- `admin/hosted_status.py:430` _section; `admin/service_health.py:58` _section
- `billing/lucy_packs.py:138` session_refs; `billing/party_pass.py:63` session_refs
- `business/content/api.py:85` workspace_of; `business/content/api_tools.py:110` workspace_of
- `business/content/api.py:96` resolve; `business/content/api_tools.py:121` resolve
- `ratelimit.py:223` enabled; `replay/middleware.py:130` enabled
- `rooms/api_common.py:119` song_json; `rooms/pulse.py:112` _song
- `engine_store/library.py:105` _config; `persistence/migrate.py:34` _config
- `routes/cloud_export.py:275` object_client; `storage/playback_api.py:50` client_context
- `ratelimit.py:175` client_ip; `rooms/api_common.py:99` client_ip
- `billing/branding.py:100` _pause_flag_on; `billing/standing.py:87` pause_on
- `cloud_brain/seams_routes.py:333` principal_of; `lucy/cloud_routes.py:243` who; `routes/cloud_mixes.py:49` allowed
- `cloud_brain/studio_routes.py:95` _read_object; `routes/hosted_render.py:139` read_object
- `rooms/first_free.py:262` _inserted; `rooms/store.py:327` passes_unique
- `business/content/schema.py:37` _tenant; `business/rooms/schema.py:33` _tenant; `business/rooms/social_schema.py:34` _tenant
- `cloud_mixes.py:51` __init__; `local_media/recipes.py:69` __init__
- `business/access/directory.py:67` _bz1_tables; `playback/zones.py:150` _bz1_tables
- `rooms/api_host.py:171` workspace; `rooms/api_social.py:473` workspace
- `billing/lucy_packs.py:109` month_bounds; `rooms/tiers.py:35` month_bounds
- `business/content/gate.py:16` on; `business/kiosk_rooms.py:37` _on
- `catalog/routes.py:113` who; `local_media/recipe_api.py:73` member
- `cloud_brain/mixes_routes.py:379` mix_changed; `routes/mixes.py:41` changed_while_building
- `identity/music_storage.py:57` __init__; `lucy/cloud_proposals.py:37` __init__
- `local_media/recipe_api.py:59` _refused; `routes/cloud_mixes.py:26` _refuse
- `planner_core/repair.py:39` _number; `render/script_json.py:67` _number
- `business/access/directory.py:75` _col; `playback/zones.py:158` _first
- `routes/business_hours.py:231` scope; `routes/business_zones.py:154` scope
- `business/content/api.py:59` _default_authorize; `business/rooms/api.py:53` default_authorize
- `business/content/api.py:128` zone_in_org; `business/content/api_tools.py:176` zone_in_org
- `billing/lucy_packs_routes.py:51` create_pack_session; `billing/offers_routes.py:77` create_pass_session
- `local_media/places.py:120` live_songs; `taste/favourites.py:19` songs_here
- `authz/assignments.py:94` get_assignment; `authz/delayed.py:238` get; `authz/grants.py:124` get_grant
- `business/venues.py:49` _venue; `business/zones.py:29` _zone
- `business/venues.py:90` get; `business/zones.py:80` get
- `lucy/conversations.py:264` _message; `lucy/events.py:131` _shape
- `cloud_brain/facts_routes.py:100` _body; `cloud_brain/seams_routes.py:138` _body
- `cloud_brain/requests_routes.py:105` _snapshot; `routes/song_requests.py:84` request_snapshot
- `billing/lucy_packs.py:83` catalogue; `billing/offers.py:140` offer_prices
- `business/orgs.py:22` _org; `mix.py:638` _as_saved
- `business/schema.py:34` _workspace; `rooms/social_schema.py:40` _guest
- `local_media/links.py:260` _lookup_lock; `song_audio.py:85` _lock
- `ai/registry.py:320` hybrid_routing_on; `lucy/local_seeds.py:31` _on
- `business/crates.py:211` _update; `business/zones.py:109` _update
- `rooms/plays.py:83` load_play; `rooms/rounds.py:144` load_round

### Copied blocks in the web code (file pairs, shared windows)

- `business/shell/pages.tsx` and `cloud/CloudSignedIn.tsx`: 16
- `media/derived.ts` and `media/store.ts`: 10
- `App.tsx` and `cloud/serverFreeControls.tsx`: 5
- `cloud/browserMoves.ts` and `views/LucyActionCard.tsx`: 5
- `media/importer.ts` and `media/journalledImport.ts`: 5
- `state/readiness.ts` and `state/workState.ts`: 5
- `cloud/uploadPage/uploadKeep.ts` and `cloud/uploadPage/uploadRun.ts`: 5
- `lucy/words.ts` and `views/LucyActionCard.tsx`: 4
- `cloud/deviceMusicDiscoveries.ts` and `dsp/stemMoves/choose.ts`: 4
- `cloud/deviceMusicRequest.ts` and `cloud/deviceMusicRequests.ts`: 4
- `business/shell/pages.tsx` and `views/LucyOverlays.tsx`: 4
- `cloud/browserMoves.ts` and `lucy/words.ts`: 3
- `dsp/seamScript.ts` and `lucy/words.ts`: 3
- `business/shell/pages.tsx` and `cloud/CloudShellPages.tsx`: 3
- `state/pollingPolicy.ts` and `state/shortcuts.ts`: 3
- `state/workState.ts` and `ui/controls.tsx`: 3
- `business/console/BillingPage.tsx` and `business/console/UsagePage.tsx`: 3
- `cloud/browserMoves.ts` and `dsp/seamScript.ts`: 2
- `dsp/seamScript.ts` and `views/LucyActionCard.tsx`: 2
- `cloud/browserMoves.ts` and `views/LibraryRow.tsx`: 2
- `cloud/browserMoves.ts` and `views/ExportJobs.tsx`: 2
- `listening-room/session.ts` and `state/pollingPolicy.ts`: 2
- `state/pollingPolicy.ts` and `views/spectrumVisuals.ts`: 2
- `state/readiness.ts` and `ui/controls.tsx`: 2
- `business/copy/shell.ts` and `business/copy/venue.ts`: 2
- `business/library/OrgLibrary.tsx` and `business/venue/VenueActivity.tsx`: 2
- `dsp/stemMoves/arrange.ts` and `dsp/stemMoves/intertwine.ts`: 2
- `business/copy/staff.ts` and `copy.ts`: 1
- `cloud/browserMoves.ts` and `cloud/onboarding/OnboardingSpine.tsx`: 1
- `cloud/onboarding/OnboardingSpine.tsx` and `views/LibraryRow.tsx`: 1
- `cloud/CloudApp.tsx` and `views/Mix.tsx`: 1
- `cloud/Gate.tsx` and `views/LibraryRow.tsx`: 1
- `dsp/analysis/beatThis/spectrogram.ts` and `rooms/qr.ts`: 1
- `ui/Icon.tsx` and `views/WorkshopPanels.tsx`: 1
- `business/copy/console.ts` and `business/copy/hours.ts`: 1

#### What became of each pair (to-do clear, 6 Dec 2026, T-20261206-6984)

Shared where the copies meant the same thing:

- `media/derived.ts` and `media/store.ts` (and a third copy in `media/artStore.ts`): the IndexedDB wrappers `settled` and `committed` live once in `media/idb.ts`.
- `App.tsx` and `cloud/serverFreeControls.tsx`: one keyboard shortcuts dialog, `shell/ShortcutsDialog.tsx`.
- `dsp/stemMoves/arrange.ts` and `dsp/stemMoves/intertwine.ts`: the hand-over to native playback is `windowPlayback` in `dsp/stemMoves/types.ts`, beside one `isRefusal` for every move and the chooser.
- `cloud/uploadPage/uploadKeep.ts` and `cloud/uploadPage/uploadRun.ts`: reading songs again is `waitingToRead` and `takeReadBack` in `cloud/uploadPage/uploadHandles.ts`.
- `business/library/OrgLibrary.tsx` and `business/venue/VenueActivity.tsx`: a failed read with Retry is `business/components/LoadFailed.tsx`, used by four more business pages that drew it by hand.
- `cloud/deviceMusicDiscoveries.ts` and `dsp/stemMoves/choose.ts`: the seeded generator (mulberry32), which the rerun also found in `listening-room/session.ts`, is `random.ts`.
- Found on the rerun: `cloud/BrowserHarmonicMatches.tsx` and `views/Links.tsx` (12) share `usePairsInLine` in `views/Links.tsx`.
- `lucy/types.ts`: `payload` is `EventPayload` (`Record<string, unknown> | null`), not `any`.

Left as they are, because the copies differ on purpose or only look alike once names and strings are masked:

- `business/shell/pages.tsx` with `cloud/CloudSignedIn.tsx`, `views/LucyOverlays.tsx` and `cloud/CloudShellPages.tsx`: one line per page, `lazy(() => import(...).then((m) => ({ default: m.X })))`. The shared part (retry, the updated panel, preloading) is already `lazyPage` in `ui/staleBuild.tsx`.
- `media/importer.ts` and `media/journalledImport.ts`: the plain and the journalled import (flag `cloud.resilient_import`) land a batch alike but save it differently and say different words; a comment in `importer.ts` says so.
- Word and status tables: `cloud/browserMoves.ts`, `views/LucyActionCard.tsx`, `lucy/words.ts`, `dsp/seamScript.ts`, `views/ExportJobs.tsx`, `cloud/onboarding/OnboardingSpine.tsx`, `state/readiness.ts`, `state/workState.ts` (itself filed as T-20261206-9028), `ui/controls.tsx`, and the copy files `business/copy/shell.ts`, `venue.ts`, `staff.ts`, `console.ts`, `hours.ts` and `copy.ts`. Each table says different things.
- Registers: `state/pollingPolicy.ts` with `state/shortcuts.ts` and `views/spectrumVisuals.ts`.
- Number and path tables: `dsp/analysis/beatThis/spectrogram.ts` with `rooms/qr.ts`, and `ui/Icon.tsx` with `views/WorkshopPanels.tsx`.
- `business/console/BillingPage.tsx` and `business/console/UsagePage.tsx`: two tables with different columns.
- Import blocks only: `business/content/ContentTools.tsx` with `business/rooms/RoomSettings.tsx`, and `business/onboarding/OnboardingPage.tsx` with `views/Workshop.tsx`.
- `admin/BulkGrant.tsx` with `admin/Segments.tsx`, and `admin/CustomersPage.tsx` with `admin/StaffOrganization.tsx`: new admin pages from the same day with the same dry-run flow and table shape but different routes, columns and words; left to the admin work.
- No longer sharing a window on the rerun: `cloud/deviceMusicRequest.ts` with `cloud/deviceMusicRequests.ts`, `listening-room/session.ts` with `state/pollingPolicy.ts`, and the `views/LibraryRow.tsx`, `cloud/Gate.tsx` and `cloud/CloudApp.tsx` pairs.

### Web exports used nowhere

- `cloud/accountOrder.ts` ORDER_MOST
- `cloud/CloudApp.tsx` CloudCredit
- `cloud/cloudOnly.ts` playsFromCloudOnly
- `cloud/cloudOnly.ts` NEWER_COPY_WORDS
- `cloud/cloudTransport.ts` useTransport
- `cloud/cloudUploadQueue.ts` uploadedHereKeepingCopies
- `cloud/DeviceMusicEmpty.tsx` LibraryEmpty
- `cloud/deviceStudio.ts` STUDIO_IMPLEMENTATION
- `cloud/folderWatch.ts` folderBusy
- `cloud/importResume.ts` registeredImportParts
- `cloud/libraryPlaces.ts` PlaceState
- `cloud/libraryState.ts` INITIAL_LIBRARY
- `cloud/libraryState.ts` libraryReducer
- `cloud/libraryState.ts` isBusy
- `cloud/libraryState.ts` overviewOf
- `cloud/measuringControl.ts` onMeasuringControl
- `devices/zonePlayback.ts` ZonePlayback
- `dsp/seamWork.ts` seamWorkBusy
- `engine/level.ts` LEVEL_IMPLEMENTATION
- `feel/hue.ts` AmbientPool
- `kiosk/controller.ts` PAIR_POLL_MS
- `kiosk/controller.ts` KioskController
- `kiosk/state.ts` healthState
- `shell/sceneTransition.ts` SHARED_NAMES
- `views/DockTransport.tsx` DockTransport
- `business/offline/commandQueue.ts` CommandQueue
- `cloud/hosted/hostedWords.ts` songNames
- `cloud/hosted/hostedWords.ts` MOVE_NAMES
- `cloud/hosted/hostedWords.ts` recordingsOf
- `cloud/hosted/hostedWords.ts` analysedWords
- `cloud/hosted/hostedWords.ts` poolWords
- `cloud/hosted/hostedWords.ts` renderDetail
- `cloud/uploadPage/uploadAway.ts` seenAway
- `cloud/uploadPage/uploadPageWords.ts` MOVED_TAB
- `cloud/uploadPage/uploadRun.ts` uploadsMoving
- `dsp/render/ids.ts` SCRIPT_SCHEMA
- `dsp/render/warpSignalsmith.ts` forgetWarpStretcher
- `lucy/face/moods.ts` MOODS

### Python functions used nowhere

- `db.py` _hashes_songs
- `hosted_analysis_cache.py` _audio_digest
- `admin/customers.py` check_read
- `lucy/tools.py` build_runtime
- `rooms/views.py` screens_paired

### Long functions

- `planner_core/choose.py` _score (227 lines) and enumerate_candidates (157)
- `workers/engine_handlers.py` analyse (168)
- `styles/wordplay.py` _ride (165) and phrase_roll (158)
- `lucy/transition_context.py` predict_transition (165)
- `lucy/cloud_ops.py` _build (160)
- `planner_core/recipes/mashup.py` script_for (159)
- `routes/song_requests.py` consider_requests (156)
- `routes/library.py` library_page (153)
