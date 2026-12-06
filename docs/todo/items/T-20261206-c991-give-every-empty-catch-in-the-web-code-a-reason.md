---
id: T-20261206-c991
title: Give every empty catch in the web code a reason, or handle the error
area: shell
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

181 empty catch blocks in web/src have no comment saying why ignoring the error is right (uploadCopies.ts 10, player.ts 6, usePlaybackDevice.ts 6, CloudShell.tsx 5 and more). Silent failures are the smell research finds most in AI-written code. Good: each one either handles the error, reports it where the page already reports problems, or carries a one-line comment saying why nothing should happen; a test fails on a new uncommented empty catch. The full list is in docs/engineering/code-smell-audit-2026-12.md.
