---
id: T-20261129-6b29
title: Let a member who answers the must-have survey agree to be emailed about it
area: billing
status: open
priority: normal
who: either
created: 2026-11-29
source: PR #172, src/selecta/survey
commit:
---

The staff console's Must-have survey page (web/src/admin/SurveyPage.tsx) names nobody: each written answer is the plan, the day and the words. That is right for privacy, but it means the owner cannot invite the members who answered Very disappointed to a willingness-to-pay talk; they have to email beta members in general.

Decide whether the form should carry one more optional tick, off by default: "SelectaDJ may email me about my answers". If yes: a column on must_have_survey (its own migration), the tick in web/src/cloud/survey/MustHaveSurvey.tsx, the member's email beside their answer only for roles with accounts.read_metadata (each read is already audited), the data export, and one more clause in the privacy notice line about survey answers (web/src/cloud/privacyNoticeDraftText.ts). Good: a member who ticks it can be invited by name, and one who does not is never shown.
