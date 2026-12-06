/**
 * Selecta 2.0 T0068 (ADR-0005): one place that says who keeps each piece of server data and how
 * often anything asks the server again. `pollingPolicy.test.ts` reads the source and fails when a
 * file starts a timer or a poll that isn't listed here, so the policy can't drift silently.
 *
 * The default is `useVisiblePoll` (web/src/ui/useVisiblePoll.ts): no reads while the tab is hidden,
 * one read straight away on return, and a slow read never piles up behind another. A timer that
 * keeps going while hidden says why.
 */

export type Hidden = 'pauses' | 'continues';

export type PollRule = {
  /** Source file under web/src. */
  file: string;
  /** What it asks the server for, or `null` when the timer never touches the server. */
  reads: string | null;
  everyMs: number | string;
  hidden: Hidden;
  why: string;
};

export const POLLING: readonly PollRule[] = [
  { file: 'devices/useZoneSpeaker.ts', reads: 'zone lease heartbeat', everyMs: 5000, hidden: 'continues', why: 'the active speaker must renew its fenced lease while the tab is hidden' },
  { file: 'kiosk/main.ts', reads: 'kiosk heartbeat, view, horizon and updates', everyMs: '250 tick; controller cadences', hidden: 'continues', why: 'the dedicated venue speaker keeps its offline horizon and lease current while hidden' },
  { file: 'business/BusinessApp.tsx', reads: 'business overview while streaming is unavailable', everyMs: 'TICK_MS', hidden: 'continues', why: 'the visual clock keeps ticking while useVisiblePoll pauses network reads in hidden tabs' },
  { file: 'business/console/HqConsole.tsx', reads: 'HQ venue state when the stream is unavailable', everyMs: 10000, hidden: 'pauses', why: 'useVisiblePoll pauses requests when the tab is hidden and refreshes on return' },
  { file: 'business/staff/useStaffCommands.ts', reads: null, everyMs: 'SWEEP_MS', hidden: 'continues', why: 'the offline command queue still expires stale commands even when the page is hidden' },
  { file: 'listening-room/audition.ts', reads: null, everyMs: 100, hidden: 'continues', why: 'follows one Listening Room audition on the audio clock to draw its progress and stop it after the transition; never reads the server' },
  { file: 'cloud/uploadPage/uploadAway.ts', reads: null, everyMs: 'LOOK_EVERY_MS (4 s), only while an upload runs', hidden: 'continues', why: 'notices an upload whose bytes stopped moving, so no time left is shown; it never reads the server and stops when no upload runs (cloud.upload_keeps_going)' },
  { file: 'shell/useMediaKeys.ts', reads: null, everyMs: 1000, hidden: 'continues', why: 'tells the OS media controls where the song is; it reads no server and the OS shows it with the tab hidden' },
  { file: 'App.tsx', reads: '/status, /mix, /drafts/{id}', everyMs: '4000 status, 1500 mix while busy, 2000 draft while busy', hidden: 'pauses', why: 'the app shell owns status, the current mix and the open draft (useVisiblePoll)' },
  { file: 'state/async.ts', reads: 'whatever a page reads with useAsync', everyMs: 'options.every', hidden: 'pauses', why: 'checks visibilityState and reads again on return' },
  { file: 'state/jobs.ts', reads: '/jobs', everyMs: 'per subscriber', hidden: 'pauses', why: 'one shared jobs snapshot for every page that shows work' },
  { file: 'ui/useVisiblePoll.ts', reads: null, everyMs: 'caller', hidden: 'pauses', why: 'the shared policy itself' },
  { file: 'views/Adder.tsx', reads: '/songs search', everyMs: 4000, hidden: 'pauses', why: 'only while something is typed' },
  { file: 'views/Drafts.tsx', reads: '/drafts', everyMs: 4000, hidden: 'pauses', why: 'drafts list (useVisiblePoll)' },
  { file: 'views/Library.tsx', reads: '/library page shown', everyMs: '4000 while searching, else 15000', hidden: 'pauses', why: 'useVisiblePoll' },
  { file: 'views/Links.tsx', reads: '/discoveries, /links, /seams/{key}', everyMs: '15000, 6000, 1500 while a render runs', hidden: 'continues', why: 'lists use useVisiblePoll; the 1500 ms timer only waits on a render the person just asked for, and stops when it is done' },
  { file: 'views/Requests.tsx', reads: '/requests, /requests/consider, /seams/{key}', everyMs: '4000, 5000, preview wait', hidden: 'pauses', why: 'the consider loop skips hidden ticks and runs again on return, except in the tab whose own player is playing the music (requests.join_while_hidden, T-20261125-4891), so a room pick joins at an unattended party; the preview wait stops once the clip is ready' },
  { file: 'views/Start.tsx', reads: '/status while scanning', everyMs: 1000, hidden: 'pauses', why: 'useVisiblePoll, only during a scan' },
  { file: 'views/WorkshopPanels.tsx', reads: '/storage', everyMs: 15000, hidden: 'pauses', why: 'useVisiblePoll' },
  { file: 'views/Lucy.tsx', reads: '/lucy/status', everyMs: 5000, hidden: 'continues', why: 'only while Lucy cannot be reached, to notice it coming back (Library/Lucy programme)' },
  { file: 'player.ts', reads: '/seams/{key} for the next transition', everyMs: '50 ms audio clock', hidden: 'continues', why: 'the music keeps playing in a hidden tab, so its next transition must still be watched' },
  { file: 'studio.ts', reads: null, everyMs: 'audio clock', hidden: 'continues', why: 'Stem Studio playback position' },
  { file: 'ui/ActivityPanel.tsx', reads: null, everyMs: 30000, hidden: 'continues', why: 'refreshes "x minutes ago" wording only' },
  { file: 'cloud/events.ts', reads: 'cloud events fallback', everyMs: 'pollMs', hidden: 'pauses', why: 'useVisiblePoll when the event stream is unavailable (Cloud programme)' },
  { file: 'cloud/checkout.ts', reads: 'checkout confirmation', everyMs: 'bounded tries', hidden: 'continues', why: 'a payment confirmation must finish; it stops after a set number of tries (Cloud programme)' },
  { file: 'cloud/CloudShell.tsx', reads: 'device availability snapshot and /status after local catalogue sweep', everyMs: 'AVAILABILITY_REFRESH_MS', hidden: 'pauses', why: 'checks local media permissions while visible, reports the metadata-only device snapshot at its cadence, and retries after the next foreground event (ADR-0457)' },
  { file: 'devices/DevicesPanel.tsx', reads: '/devices', everyMs: 15000, hidden: 'pauses', why: 'useVisiblePoll: the device list is presentation only, read again on return (W3 adoption)' },
  { file: 'devices/usePlaybackDevice.ts', reads: 'remote playback state and heartbeat', everyMs: '1000 or 2000', hidden: 'continues', why: 'remote playback keeps going while this tab is hidden (Cloud programme)' },
  { file: 'devices/PlayingBar.tsx', reads: null, everyMs: 1000, hidden: 'continues', why: 'clock text only' },
  { file: 'devices/RemoteListen.tsx', reads: null, everyMs: 500, hidden: 'continues', why: 'the position text and seek bar of the remote, worked out from the session anchor; it reads no server and runs only while the speaker is playing' },
  { file: 'devices/useHoldings.ts', reads: 'which songs each device of the account can open', everyMs: 'HOLDINGS_EVERY_MS', hidden: 'pauses', why: 'pauses background reads while hidden and refreshes immediately on return to visible, ignoring last_seen_at-only ticks (ADR-0475, T-20261130-ec66)' },
  { file: 'cloud/AccountLayout.tsx', reads: null, everyMs: 1500, hidden: 'continues', why: 'which settings section is in view, for the section list; it measures the page and reads no server (cards arrive after the first measure, so a scroll listener alone would miss them)' },
  { file: 'devices/audioSpeaker.ts', reads: null, everyMs: 'fade steps', hidden: 'continues', why: 'volume fade' },
  { file: 'rooms/RoomPanel.tsx', reads: '/rooms/current', everyMs: 3000, hidden: 'pauses', why: 'useVisiblePoll: the host panel reads the room only while it is on screen, and at once on return (W3 adoption)' },
  { file: 'cloud/BrowserHarmonicMatches.tsx', reads: '/discoveries, /discoveries/progress; POST /discoveries/catch-up while songs are left to compare and cloud.harmonic_background is off', everyMs: '15000; CATCH_UP_MS (4000) while comparing with cloud.harmonic_background off', hidden: 'pauses', why: 'useVisiblePoll; songs are measured in spare time, so new pairs turn up while the page is open. The key-profile pairs are answered in this browser (cloud.browser_harmonic); the account’s chord matches, their progress and each sweep call are the server’s (GET /api/discoveries, /api/harmonic-matches/progress and /sweep, cloud.harmonic_matches). With cloud.harmonic_background on the sweep runs in SelectaDJ’s background maintenance and the page only reads the progress every 15 s; off, the sweep is called while the page is open and songs are left' },
  { file: 'cloud/uploadChecks.ts', reads: 'POST /uploads/checks for every upload a worker is still checking, in one request', everyMs: 'POLL_MS (8000), only while an upload is being checked', hidden: 'continues', why: 'storage.upload_check_worker: an upload keeps going in a hidden tab (cloud.upload_keeps_going), so its songs’ checks must still be answered there; the live updates carry most answers (upload.checked) and this one batched read covers a tab whose stream is blocked, stopping when nothing is being checked' },
  { file: 'cloud/StatusBannerLine.tsx', reads: '/status-banner', everyMs: 'STATUS_BANNER_POLL_MS (5 min)', hidden: 'pauses', why: 'cloud.status_banner: the banner staff publish from the console, read once when the shell opens and again every five minutes while the page is on screen (useVisiblePoll)' },
  { file: 'cloud/uploadPage/uploadReadiness.ts', reads: 'POST /hosted/songs/ready for the songs an upload added that are still being analysed, a few hundred at a time', everyMs: 'READY_EVERY_MS (10000), only while an added song is still being analysed', hidden: 'pauses', why: 'cloud.upload_pipeline: Upload music and the line above other pages count the songs ready to mix; useVisiblePoll stops while hidden and backs off after failures, and the asking ends when every added song is ready, failed or too long' },
  { file: 'cloud/deviceMusicPlayer.ts', reads: null, everyMs: 500, hidden: 'continues', why: 'redraws the browser player position only; never reads the server (ADR-0457)' },
  { file: 'cloud/ConnectionBanner.tsx', reads: null, everyMs: 1000, hidden: 'continues', why: 'counts down to the next connection try and clears "Back online" only while either shows; the probe itself is connection.ts (cloud.offline_shell)' },
  { file: 'cloud/ImportChip.tsx', reads: null, everyMs: 1000, hidden: 'continues', why: 'counts down "Trying again in 8 s" only while an import waits for the service; never reads the server (cloud.resilient_import)' },
  { file: 'cloud/ImportStatus.tsx', reads: null, everyMs: 1000, hidden: 'continues', why: 'counts down "Trying again in 8 s" only while an import waits for the service; never reads the server (cloud.resilient_import)' },
  { file: 'cloud/UnfinishedUploads.tsx', reads: '/uploads/{id}', everyMs: 'RECHECK_MS (30 s)', hidden: 'continues', why: 'only while an upload waits because storage refused it: reading it starts it once storage answers, so the person can be told to finish (staging walkthrough item 2)' },
  { file: 'display/social.ts', reads: null, everyMs: 'countdown tick', hidden: 'continues', why: 'moves the digits of a voting round countdown on the TV display between looks, on the server clock, and stops itself when the round closes; never reads the server (room social)' },
  { file: 'guest/social/social.ts', reads: null, everyMs: 'countdown tick', hidden: 'continues', why: 'moves the digits of a voting round countdown on a guest phone and stops itself when the round closes; the look that follows is asked once, not by this timer (room social)' },
  { file: 'rooms/RoomPresets.tsx', reads: '/rooms/{id}/pulse (the room vibe line)', everyMs: 5000, hidden: 'pauses', why: 'useVisiblePoll: the host sees which way the guests lean while the room is live and rooms.vibe_pulse is on; it stops while hidden and when the room closes (rooms.vibe_pulse)' },
  { file: 'rooms/RoomSocial.tsx', reads: 'the room voting round', everyMs: 5000, hidden: 'continues', why: 'the host sees a voting round and its votes while rounds are switched on for the room; it stops when rounds are off or the panel closes (room social)' },
  { file: 'cloud/installMoments.ts', reads: null, everyMs: 'POLL_MS (15 s), and on return to the tab', hidden: 'continues', why: 'counts listening time and how long an import has run here to find a good moment to offer installing; reads no server, and a hidden tab is never offered anything (app.install)' },
  { file: 'ui/staleBuild.tsx', reads: '/index.html (the site, not the API)', everyMs: 'VERSION_CHECK_MS (30 min), and on return to the tab', hidden: 'pauses', why: 'whether a newer build is live, for the quiet "A new version is ready" line shown when nothing plays; plus a 15 s tick that reads no server (product audit gap 4)' },
  { file: 'admin/WorkersPage.tsx', reads: '/admin/hosted/status (the Workers page)', everyMs: 30000, hidden: 'pauses', why: 'staff watch hosted processing recover while the page is open; useVisiblePoll stops while hidden (admin console)' },
  { file: 'admin/ServiceHealthPage.tsx', reads: '/admin/health (the Service health page)', everyMs: 30000, hidden: 'pauses', why: 'staff watch memory, request times and the upload queue recover while the page is open; useVisiblePoll stops while hidden (admin console)' },
  { file: 'admin/AdminArea.tsx', reads: 'admin pending actions and security alerts (the notification bell)', everyMs: '60000 bell; 15000 tick that reads no server', hidden: 'continues', why: 'staff must see a waiting dangerous action or a new alert; the 15 s tick only counts down the change window (admin console)' },
  { file: 'views/MixMap.tsx', reads: null, everyMs: 500, hidden: 'continues', why: 'the mix map playhead follows the song position from the local player only while a song plays; it reads no server (editor.phone_layout)' },
  { file: 'engine/scheduler.ts', reads: null, everyMs: 'audio clock tick', hidden: 'continues', why: 'schedules the next song and seam on the audio clock while music plays in a hidden tab (ADR-0457)' },
  { file: 'cloud/try/blendEngine.ts', reads: null, everyMs: 'FOLLOW_MS (100)', hidden: 'continues', why: 'follows one try-it blend on the audio clock to draw its progress and stop it when the blend has played; it runs only while that blend plays, stops with it, and never reads a server (the landing page try-it)' },
  { file: 'cloud/survey/MustHaveSurvey.tsx', reads: '/account/survey, once a visit at a quiet moment, and again only after the account was busy', everyMs: 'LOOK_MS (2 s), and on return to the tab', hidden: 'continues', why: 'looks at the page for a quiet moment to ask the must-have survey, and takes the question away when music starts; the timer itself reads no server, a hidden tab is never asked anything, and it stops once the member has answered, declined or is not to be asked this visit (account.must_have_survey)' },
];

/** Who keeps each shared piece of server data. Anything else is read by the page that shows it. */
export const CACHE_OWNERS: readonly { resource: string; owner: string; others: string }[] = [
  { resource: 'status (counts, steering, flags)', owner: 'App.tsx', others: 'pages get it as `status` and ask for a refresh with `refreshStatus`' },
  { resource: 'current mix', owner: 'App.tsx', others: 'pages get `mix` and replace it only through `setMixData` with a server answer' },
  { resource: 'open draft', owner: 'App.tsx', others: 'the editor gets it as `draftData`' },
  { resource: 'jobs and failures', owner: 'state/jobs.ts', others: 'useJobsStatus subscribers share one snapshot and one timer' },
  { resource: 'import progress (this device)', owner: 'cloud/importSession.ts', others: 'ConnectMusic, the onboarding spine and the shell import chip subscribe to one snapshot' },
  { resource: 'export jobs', owner: 'views/exportStore.ts', others: 'Export panels subscribe to one store' },
  { resource: 'preferences', owner: 'state/prefs.ts', others: 'kept in this browser, not on the server' },
];
