---
id: T-20261130-252a
title: Each Cloud request resolves the signed-in account two or three times
area: infra
status: doing
priority: high
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit:
---

Measured on SQLite: most signed-in Cloud requests read the principal twice (users, session_revocations, workspaces, role_assignments in their own transaction each time): once in the account middleware and once in the route (GET /api/account/labs 18 statements and 4 transactions, GET /api/uploads 16 and 4, POST /api/uploads/plan reads it three times: middleware, workspace(), uploader()). Routes that gate themselves also read the plan and the person's flag choices again (2x entitlement_snapshots, 2x user_flag_preferences per request). On PostgreSQL each statement is a round trip and each transaction a pooled connection. Good looks like: the middleware's principal and cloud_gate.Reading are kept for the request (as flags.bound already is) and reused, with the suspended-account refusal still applied where a route asks for it; about 6 to 9 statements and 1 to 2 transactions fewer per request. Not done in the sweep: it changes identity code and wants its own tests for revocation and suspension.
