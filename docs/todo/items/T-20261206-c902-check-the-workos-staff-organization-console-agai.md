---
id: T-20261206-c902
title: Check the WorkOS staff organization console against staging
area: admin
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

admin.workos_staff (T-20261124-911c, 78b4dbd6 and 10708ab9) was built against WorkOS's API reference and tested only with a fake WorkOS and the local identity provider. On staging (WorkOS key and SELECTA_STAFF_ORGANIZATION_ID set), open Staff and security, Staff: the members, MFA factors and invitations should read; give a test account a role and check it joins the staff organization in the WorkOS dashboard, revoke it and check the membership is deactivated. One thing to confirm there: memberships are listed one status at a time (statuses=active, then inactive, then pending) because the reference does not say how the statuses array is written in a query string.
