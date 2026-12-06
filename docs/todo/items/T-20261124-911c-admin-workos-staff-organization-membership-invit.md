---
id: T-20261124-911c
title: Admin: WorkOS staff-organization membership, invitations and MFA state from the console
area: admin
status: done
priority: high
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 10708ab9
---

The membership, invitation, authentication-factor and organization endpoints must be checked against WorkOS's reference first (the fetch tool cannot reach workos.com). Until then the Staff page gives the manual WorkOS dashboard steps. Good: Add staff member also adds them to the staff organization, revocation removes them, Staff and System show each person's real MFA state.

2026-12-06: Built in 78b4dbd6 (the lead's wip(admin) commit) and finished in 10708ab9. identity/workos.py: memberships, invitations (never the token or accept link) and a user's auth factors (never the TOTP secret), checked against WorkOS's API reference; admin/workos_staff.py: giving a role adds the person to the staff organization, revoking their last role deactivates the membership, neither fails the role change; Staff shows each person's MFA, who is out of step and open invitations with add, remove, invite, resend and revoke (Careful, audited); System counts staff with a second factor; the organization's MFA policy stays a WorkOS dashboard setting (no API for it); devstack/identity_staff.py answers the same calls locally; behind admin.workos_staff. tests/test_admin_workos_staff.py (6, SQLite), test_dev_identity_staff.py, StaffOrganization.test.tsx and AdminArea.test.tsx passed. Staging check filed as T-20261206-c902
