---
id: T-20261129-d57e
title: Business console: Read the terms opens page not found, because /legal/business/terms has no page
area: legal
status: open
priority: high
who: owner
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit:
---

The business console's SelectaDJ business terms card (web/src/business/settings/LicensingCards.tsx) asks an owner to 'read and accept' the business terms and links 'Read the terms' to the address the server sends, /legal/business/terms (BUSINESS_TERMS_PATH in src/selecta/business/terms.py). Nothing serves that address, so the link opens 'page not found' and a person is asked to accept terms they cannot read. This is the business half of T-20261124-c389 (legal pages at real addresses). What the owner needs to do: supply the business terms text. Then Claude can publish it at that address and add a test that the address answers. Business workspaces are behind flags that are off by default, so this reaches pilot organisations only today.
