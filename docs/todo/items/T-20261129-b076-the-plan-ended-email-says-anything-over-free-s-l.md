---
id: T-20261129-b076
title: The plan ended email says anything over Free's limits stays as it is, but saved exports are later removed
area: billing
status: done
priority: normal
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 946fb1b5
---

src/selecta/notify/billing_mail.py plan_ended and the paused-plan email say 'nothing has been deleted. Anything over Free's limits stays as it is'. True on the day. For an account with a cloud library, exports saved under the old plan are then removed by storage.export_expiry once Free's 7 days have run from the day of the drop (src/selecta/storage/export_expiry.py shortened_at). The email should say so, only to an account that has saved exports: how many days they are kept and to download any they want. Accounts whose music is on their devices have no saved exports and need no such line.

2026-12-06: billing_mail.saved_exports counts the account's kept exports and when Free's retention removes them (storage.export_expiry retention_days and shortened_at, the same sum the Library's kept-until date uses). The plan ended and plan paused emails add one line with the count, the day and 'download any you want to keep from your Library', only when there are exports and cloud.export_expiry is on; others keep the old words. tests/test_cloud_billing_emails.py passed. Final commit 946fb1b5.
