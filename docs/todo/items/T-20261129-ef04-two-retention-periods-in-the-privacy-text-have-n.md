---
id: T-20261129-ef04
title: Two retention periods in the privacy text have no job behind them
area: legal
status: done
priority: high
who: either
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 0c8d23e3
---

docs/saas/12-security-privacy-legal.md section 12.4 and the draft privacy notice say Lucy conversations are removed after 24 months without use, and that originals are deleted 12 months after a lapsed account stays over its storage limit, with warnings. Neither is enforced: no maintenance task removes idle Lucy conversations (src/selecta/lucy/cloud_store.py has no such purge, src/selecta/maintain.py schedules none), and src/selecta/notify/emails.py says the storage deletion warnings have their words but nothing schedules them and the deletion is not built. Rooms guest data (30 days, rooms/purge.py), audit rows (2 years) and export keeping times are enforced. Good: either build the two jobs, or the owner decides the notice says only what is enforced. The notice must not be published stating either until then.

2026-12-06: Both jobs built, behind flags that ship off and run dry while off (never deleting outside tests): lucy/conversation_retention.py (lucy.conversation_retention, daily task lucy_retention: conversations whose updated_at is over 730 days old, removed as the member's own Delete does, 500 a run) and billing/lapsed_originals.py (billing.lapsed_originals, hourly task lapsed_originals beside emails: Free accounts over their limit; the 60-day warning a year in less 60 days, then 30 and 7; deletion day 60 days after the first warning and never before a year; each warning and the deletion audited, which is the job's memory; no verified address means no warning and no deletion; every live upload tombstoned through the normal deletion with its 30-day recovery). Which uploads go follows the existing warning email ('your uploaded songs will be deleted'); the owner can change that before switching on. The privacy draft's notes and doc 12 say the jobs exist and are off. tests/test_retention_jobs.py and the maintenance service tests passed. Final commit 0c8d23e3.
