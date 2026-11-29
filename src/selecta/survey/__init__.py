"""Surveys SelectaDJ asks its own members, kept with the account.

One survey so far: the must-have survey (`must_have`), which follows Sean Ellis's question as
Superhuman used it (docs/research/worth-paying-for.md, section 4.6). A member who has really used
SelectaDJ is asked once, at a quiet moment, how they would feel if they could no longer use it,
with three optional questions in their own words. The staff console shows the share who would be
very disappointed against the 40% bar.

- `schema`: the one table, a row per workspace and member.
- `must_have`: who is asked and when, keeping an answer or a "Not now", the tally, and what
  account deletion, the data export and retention do with it.
- `routes`: the member's three routes and the staff console's two.
"""
