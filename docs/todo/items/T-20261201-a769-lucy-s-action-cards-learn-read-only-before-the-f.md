---
id: T-20261201-a769
title: Lucy's action cards learn read-only before the first press
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-web (web lane of docs/engineering/lucy-actions.md)
commit: 6b2513fa
---

The action card's read-only state appears only after a press is refused with 403 not_allowed: the contract gives the card no field saying the member may not act, so a member without edit rights still sees the buttons until they press one. Good: the action (or the snapshot) says whether this member may act, and the card is read-only from the start; the 403 path stays as the fallback.

2026-12-06: The snapshot carries actions_read_only (cloud_actions.read_only, the routes' own checks and words); the cards read it through ActionHandlers.readOnly; 403 stays the fallback.
