---
id: T-20261125-6b8d
title: Onboarding Remote step: a pairing QR that assembles
area: devices
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 3a3dafe9
---

Plan 3.1 says the onboarding Remote step's QR assembles. The step (web/src/cloud/onboarding/steps.tsx RemoteStep) only points to Devices; no pairing code or QR is created during onboarding. Good: the step offers a real pairing QR from the devices pairing API, drawn with the rooms feel-qr-wave arrival (opacity only, so it scans as drawn), with Skip kept.

2026-12-06: There is no devices pairing API: every signed-in browser of the account is a remote (ADR-0475), so the QR opens this SelectaDJ's /listen and the phone signs in. Drawn with qrSvg's wave bands and the room QR's opacity-only feel-qr-wave rule (feel-rooms.css selector widened, no new keyframes); Finish kept; behind devices.remote_qr. The old words sent people to pair in Devices, which never existed. remoteStep.test.tsx passes.
