---
id: T-20261126-63ba
title: Run the very-disappointed survey and willingness-to-pay talks with beta members
area: billing
status: done
priority: high
who: owner
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: db5c1c90
---

Before prices are locked, ask beta members Sean Ellis's question, 'How would you feel if you could no longer use SelectaDJ?'. Superhuman used 40% 'very disappointed' as its bar. Also hold short willingness-to-pay conversations (Ramanujam, Monetizing Innovation): what would you pay, for which feature, compared with what. A near-100% yes with no pushback means the price is too low. Claude can build the survey page and tally if wanted; the conversations are the owner's.

2026-11-29: the survey is built (PR #172). A signed-in Cloud member who has really used SelectaDJ (the owner of a personal workspace with transitions made on at least three days, a week or more apart) is asked the four questions once, at a quiet moment, never while music plays or a room is open; Not now asks once more two weeks later and a second Not now ends it. Flag `account.must_have_survey`, on in the build. Answers are kept with the account for up to two years, are in Download my data and go with the account. The staff console has a Must-have survey page (`/admin/survey`, flag `admin.must_have_survey`): the share against the 40% bar, the counts, a plan filter, and what members wrote, the very disappointed first, with no account named. Code: `src/selecta/survey`, `web/src/cloud/survey`, `web/src/admin/SurveyPage.tsx`; migration `sv1129mh01`.

What is left is the owner's and has its own item, T-20261129-e68a: decide when the survey starts, read the tally, and hold the willingness-to-pay talks. Follow-ups: T-20261129-6b29 (let a member agree to be emailed about their answers) and T-20261129-84f3 (a browser walk of the prompt and form).
