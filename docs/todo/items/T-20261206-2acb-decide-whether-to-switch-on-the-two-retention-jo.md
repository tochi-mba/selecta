---
id: T-20261206-2acb
title: Decide whether to switch on the two retention jobs, after reading their dry-run counts
area: legal
status: open
priority: normal
who: owner
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

T-20261129-ef04 (0c8d23e3) built the jobs the privacy text promises, both off: lucy.conversation_retention (Lucy conversations unused for 24 months) and billing.lapsed_originals (a Free account's uploads deleted a year over its limit, after emails 60, 30 and 7 days ahead; every live upload, as the existing warning email says). Off, each logs what it would do on the maintenance leader ('Lucy conversations unused for 24 months: N found' and 'Lapsed accounts over their limit: ...'). Switching either on deletes member data, so it is yours. Good looks like: the counts read on staging and production, a yes or no for each flag, and, once a flag is on, the privacy notice's bracketed note for that row replaced by the plain period.
