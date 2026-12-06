---
id: T-20261206-c991
title: Give every empty catch in the web code a reason, or handle the error
area: shell
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: 51c59df9
---

181 empty catch blocks in web/src have no comment saying why ignoring the error is right (uploadCopies.ts 10, player.ts 6, usePlaybackDevice.ts 6, CloudShell.tsx 5 and more). Silent failures are the smell research finds most in AI-written code. Good: each one either handles the error, reports it where the page already reports problems, or carries a one-line comment saying why nothing should happen; a test fails on a new uncommented empty catch. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: Every empty catch in web/src product code now handles the error or carries a one-line reason on its line or the line above (fe2d27bd, 51c59df9). Five hid a real failure and now report it, each with a test: Lucy rename and memory edit (LucyLx.test.tsx), Save and play claiming playing after a failed start (LucyApprove.test.tsx), a refused Lucy stop from the booth or spotlight (LucyHost.stop.test.tsx), the admin portal link said copied when the copy failed (StripeLive.test.tsx), a refused Web Locks request left no tab answering (audioTab.test.ts). The guard test comes with T-20261206-6b90.
