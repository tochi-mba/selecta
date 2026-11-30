---
id: T-20261130-8c24
title: An idle Cloud page asks the server about 57 times a minute
area: shell
status: open
priority: high
who: either
created: 2026-11-30
source: web optimisation sweep 2026-11-30 (branch perf/sweep-web)
commit:
---

With nothing playing, an open Make a Mix page keeps asking: /api/playback/session every 2 s (30 a minute, 60 on the speaker; devices/usePlaybackDevice.ts, REMOTE_POLL_MS and SPEAKER_POLL_MS in playbackWire.ts, and it does not stop in a hidden tab), /api/requests every 4 s while the page is looked at (15 a minute; views/Requests.tsx), /api/room-requests about 8 a minute (measured in jsdom with a mocked API; ROOM_REFRESH_MS 6 s in cloud/deviceMusicRequests.ts) and /api/local-media/holdings every 15 s (4 a minute, hidden too; devices/useHoldings.ts). The session and requests rates are read from the code and match what the owner saw on staging; they were not counted against the real service. The server already says most of this on the event stream: playback.state, playback.moved, playback.stopped, requests.room, devices.holdings and devices.default_speaker. Good looks like: while the stream is live, a page that is not the speaker looks at the session when a playback event arrives and otherwise only every 15 to 30 s (and at once when the tab is looked at again); room requests and holdings are read on their events and on a slow timer; the member's own requests get a topic of their own or a slower look. Each is a change a member could notice, so each goes behind a flag, and the session one needs someone who knows the lease and device presence rules (does a look count as the device being here?) before it is touched. Saving: about 50 of the 57 requests a minute for every idle tab.
