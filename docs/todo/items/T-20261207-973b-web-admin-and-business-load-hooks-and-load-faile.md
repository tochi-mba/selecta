---
id: T-20261207-973b
title: Web: admin and Business load hooks and load-failed notes onto state/async.ts and ui/controls.tsx
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane web-homes, 2026-12-07
commit:
---

T-20261207-a10b left these: admin/parts.tsx:useLoad (33 call sites) and business/venue/useVenue.ts:useLoad (19) still each hold their own load logic beside state/async.ts:useLoaded. They differ: both take a deps array holding client objects where useLoaded takes a string key, admin keeps its data on reload and says 'taking too long' after 20 s, Business returns set() and the raw error. Good: useLoaded gains a deps form that keeps the last data on reload and an optional too-long limit, then the admin and Business sites move to it folder by folder with their tests. Same for the two load-failed notes left: business/components/LoadFailed.tsx ('Retry', plain markup) and admin/ui.tsx:Problem ('Try again', admin-error class) beside ui/controls.tsx:Problem; fold them after a look at the admin and Business pages at phone and desktop widths, since the words and classes change.
