---
id: T-20261129-ef04
title: Two retention periods in the privacy text have no job behind them
area: legal
status: doing
priority: high
who: either
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit:
---

docs/saas/12-security-privacy-legal.md section 12.4 and the draft privacy notice say Lucy conversations are removed after 24 months without use, and that originals are deleted 12 months after a lapsed account stays over its storage limit, with warnings. Neither is enforced: no maintenance task removes idle Lucy conversations (src/selecta/lucy/cloud_store.py has no such purge, src/selecta/maintain.py schedules none), and src/selecta/notify/emails.py says the storage deletion warnings have their words but nothing schedules them and the deletion is not built. Rooms guest data (30 days, rooms/purge.py), audit rows (2 years) and export keeping times are enforced. Good: either build the two jobs, or the owner decides the notice says only what is enforced. The notice must not be published stating either until then.
