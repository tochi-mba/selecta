---
id: T-20261130-252a
title: Each Cloud request resolves the signed-in account two or three times
area: infra
status: done
priority: high
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit: f2f819b0
---

Measured on SQLite: most signed-in Cloud requests read the principal twice (users, session_revocations, workspaces, role_assignments in their own transaction each time): once in the account middleware and once in the route (GET /api/account/labs 18 statements and 4 transactions, GET /api/uploads 16 and 4, POST /api/uploads/plan reads it three times: middleware, workspace(), uploader()). Routes that gate themselves also read the plan and the person's flag choices again (2x entitlement_snapshots, 2x user_flag_preferences per request). On PostgreSQL each statement is a round trip and each transaction a pooled connection. Good looks like: the middleware's principal and cloud_gate.Reading are kept for the request (as flags.bound already is) and reused, with the suspended-account refusal still applied where a route asks for it; about 6 to 9 statements and 1 to 2 transactions fewer per request. Not done in the sweep: it changes identity code and wants its own tests for revocation and suspension.

2026-12-06: 2026-12-06: the account middleware keeps its principal and (for GET and HEAD) its reading of the plan, rules and choices for the request (identity/request_scope.py); principal_or_refusal reuses it for the same claims and workspace and still refuses a suspended account on a write. tests/test_cloud_flag_gate.py::test_a_signed_in_request_resolves_its_account_once (fails without the reuse: 2 session_revocations reads) and test_a_read_only_request_reuses_the_accounts_reading_and_a_write_reads_again passed; tests/test_cloud_identity.py -k suspend passed.
