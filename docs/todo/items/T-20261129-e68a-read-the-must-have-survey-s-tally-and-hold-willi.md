---
id: T-20261129-e68a
title: Read the must-have survey's tally and hold willingness-to-pay talks with beta members
area: billing
status: open
priority: high
who: owner
created: 2026-11-29
source: docs/research/worth-paying-for.md section 7 row 13; follows T-20261126-63ba
commit:
---

The must-have survey is built and asks by itself (PR #172). What is left is yours.

1. Decide when it starts. The flag account.must_have_survey is on in the build, so it starts with the next deploy: a member is asked once, at a quiet moment, only after transitions were made for them on at least three days, a week or more apart. To hold it back (for example until the privacy page is published, T-20261124-c389), open the staff console, Flags, account.must_have_survey and switch it off for everyone, or set SELECTA_FLAGS=-account.must_have_survey on the API service. To ask only some members, add a rule there by plan or by percentage. Answers already given are kept either way.

2. Read the tally: staff console, Must-have survey (/admin/survey). It shows the share who would be very disappointed without SelectaDJ against the 40% bar, the counts, the same by plan, and what members wrote, the very disappointed first. Wait for about 40 answers before trusting the share. The method: read what the very disappointed give as the main benefit, then what the somewhat disappointed with the same benefit ask for under How to improve.

3. Hold five to ten short willingness-to-pay talks with beta members (Ramanujam, Monetizing Innovation): what would you pay, for which feature, compared with what. A near-100% yes with no pushback means the price is too low. The survey never names who answered, so invite members yourself by email (T-20261129-6b29 would add a tick that lets a member agree to be contacted).

4. Use both before prices are locked (docs/research/worth-paying-for.md section 7, rows 5 and 13).

Good looks like: a share with at least 40 answers behind it, notes from the talks, and a price decision that cites both.
