---
id: T-20261222-990c
title: Take the Pillow advisory ignore out of the audit jobs once Pillow ships a fix
area: ci
status: open
priority: normal
who: claude
created: 2026-12-22
source: PR #241, owner decision 2026-12-22
commit:
---

test.yml (python-advisories) and nightly.yml (pip-audit) pass --ignore-vuln GHSA-rr9w-vmjp-9cg9: Pillow 13.0.0's ImageMath advisory had no fixed version on 2026-12-22 and nothing here uses ImageMath. When a fixed Pillow is released: bump it in uv.lock, remove the flag and its comment from both workflows, and see both audits pass without it.
