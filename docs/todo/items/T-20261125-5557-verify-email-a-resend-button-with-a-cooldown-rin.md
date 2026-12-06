---
id: T-20261125-5557
title: Verify email: a Resend button with a cooldown ring
area: shell
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: d2d28257
---

Plan 3.1 asks the verify-email gate (web/src/cloud/Gate.tsx VerifyEmail) for a resend action whose cooldown shows as a ring emptying over the real wait. There is no endpoint to resend the verification email today (WorkOS hosted sign-in sends it; src/selecta has no resend route). Good: a server route that asks WorkOS to resend, rate limited, returning the real seconds until the next resend is allowed; the gate shows Resend email with a ring that empties over exactly that time (no ring under Still), and says when it was sent.

2026-12-06: lane ui. POST /api/account/verification-email (identity/routes.py, identity/verify_email.py) asks WorkOS to send the email again (WorkOSClient.send_verification_email): one a minute and five an hour per person, in rate_buckets under a hash of the user id, rows forgotten after an hour, the send given back if WorkOS fails. It answers retry_after_s; a refusal is 429 verification_email_wait with Retry-After. The gate's Resend email waits exactly that long behind a ring that empties over it (none under Still or reduced motion, where it names the time), and says when the email went. Flag cloud.verify_email_resend (cloud.json, operations exclusion: the gate shows before an account exists). Also: the self-only route list, a strict request bucket, and the local identity fake answers the same call. Tests: tests/test_cloud_verify_email.py, web/src/cloud/Gate.verifyEmail.test.tsx. The e2e AuthKit fake (tests/e2e_cloud_authkit.py) does not answer it yet; docs/flags.md needs regenerating.
