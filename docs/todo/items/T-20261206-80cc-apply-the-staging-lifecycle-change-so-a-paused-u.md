---
id: T-20261206-80cc
title: Apply the staging lifecycle change so a paused upload keeps its parts for a week
area: infra
status: open
priority: normal
who: either
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06 (T-20261130-df71)
commit:
---

infra/r2/lifecycle.tf.json now aborts unfinished multipart uploads in sel-staging after 7 days (was 1) and deletes staged objects after 9 (was 2). The app keeps an upload session alive while parts are asked for, never past 7 days less an hour (storage/uploads.py keep_alive, UNFINISHED_LIFETIME). Until the rule is applied, a song paused over a day still loses its parts and the page starts it again (no worse than before). What to do: run tofu apply for the R2 lifecycle on the staging account (and production when it ships); then on staging, start a big upload, pause it, wait over a day, carry on, and check only the missing parts are sent. Also check whether R2 dates a finished multipart object from its start or its finish (the 9-day delete rule allows either).

2026-12-06: staging dashboard settings are delegated to Claude (remote control through Helium), so either can do it: Cloudflare dashboard, R2, sel-staging, Settings, Object lifecycle rules, matching infra/r2/lifecycle.tf.json; or tofu apply with the account's token.
