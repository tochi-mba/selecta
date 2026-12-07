---
id: T-20261207-a6b1
title: One way to ask who is calling in Cloud routes instead of 52 inline copies
area: security
status: open
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

`principal_for(engine, claims, request.headers.get("x-workspace-id"))` is written 52 times in 40 files, and `member`, `who`, `principal`, `workspace` and `store_for` wrap it again, while identity/route_access.py:allowed_principal (principal, can(), 403) is used 6 times. Each copy is a place a permission check can be forgotten. Good: allowed_principal takes the refusal code, a second helper answers 'a business workspace or 404', every route uses one of them, and the answers tests pin (billing_not_permitted, business NOT_FOUND) stay.
