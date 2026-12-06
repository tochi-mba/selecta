---
id: T-20261201-f3ea
title: Lucy actions without the account mix (device-music accounts)
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit: 5ce571f9
---

Actions are offered only with cloud.brain and cloud.account_mixes on, since the mix kinds change the account mix. Accounts without the cloud library therefore get no action cards at all, not even song marks or rooms. Good: offer the non-mix kinds there too (a binding with only those), or bring account mixes to every account.

2026-12-06: Non-mix kinds (song marks, rooms, moving the music) are offered without the account mix behind lucy.actions_own (cloud_shell.json, off by default): own tool binding and prompt version cloud-lucy-plan-2-actions-own-1. Turning it on is a flag rule; docs/flags.md needs the lead's regeneration.
