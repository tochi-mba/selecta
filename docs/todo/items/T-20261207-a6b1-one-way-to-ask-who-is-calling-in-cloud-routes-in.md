---
id: T-20261207-a6b1
title: One way to ask who is calling in Cloud routes instead of 52 inline copies
area: security
status: done
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 318c8b61b
---

`principal_for(engine, claims, request.headers.get("x-workspace-id"))` is written 52 times in 40 files, and `member`, `who`, `principal`, `workspace` and `store_for` wrap it again, while identity/route_access.py:allowed_principal (principal, can(), 403) is used 6 times. Each copy is a place a permission check can be forgotten. Good: allowed_principal takes the refusal code, a second helper answers 'a business workspace or 404', every route uses one of them, and the answers tests pin (billing_not_permitted, business NOT_FOUND) stay.

2026-12-07: identity/route_access.py now holds principal_of, allowed_principal (refusal code and message), business_principal (404 not_found) and role_name; the 52 inline header reads and the member/who/principal pass-through wrappers are gone (wrappers that build a store or return an id stay, calling the helpers). The same commit fixes dict(rows) on a CursorResult (content/store.py, engine_store/library_writes.py) from the lint pass. Passed: test_smell_guards, test_file_length, test_cloud_api_import_weight, test_flags, test_bz_billing_routes, test_cloud_lucy_packs_routes, test_sec_bw_audit, test_cloud_brain_bridges, test_business_workspace_routes, test_cloud_brain_facts; test_cloud_tenant_isolation passed every test it reached before the 10 minute limit.
