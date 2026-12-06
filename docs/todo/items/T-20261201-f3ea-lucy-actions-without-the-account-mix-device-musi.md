---
id: T-20261201-f3ea
title: Lucy actions without the account mix (device-music accounts)
area: lucy
status: doing
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit:
---

Actions are offered only with cloud.brain and cloud.account_mixes on, since the mix kinds change the account mix. Accounts without the cloud library therefore get no action cards at all, not even song marks or rooms. Good: offer the non-mix kinds there too (a binding with only those), or bring account mixes to every account.
