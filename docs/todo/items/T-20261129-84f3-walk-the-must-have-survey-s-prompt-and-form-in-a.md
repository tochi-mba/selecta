---
id: T-20261129-84f3
title: Walk the must-have survey's prompt and form in a real browser, phone to TV
area: shell
status: open
priority: high
who: claude
created: 2026-11-29
source: PR #172, web/src/cloud/survey
commit:
---

The must-have survey's prompt and form (web/src/cloud/survey/MustHaveSurvey.tsx, flag account.must_have_survey) are covered by Vitest and by the server's tests, but nothing opens them in a real browser: the Cloud flag sweep only proves the pages close up with the flag off, because a member is asked only after a week of transitions and a minute on a quiet page.

Wanted: a Playwright spec in web/e2e-cloud with a member whose workspace has seam_history rows on three days over a week (tests/must_have_survey_kit.py listened() shows the rows), that waits out the first minute (or shortens FIRST_LOOK_MS through a test hook), sees the quiet line on Library, opens the drawer, answers with the keyboard alone, and runs axe on the open drawer; then the same at 320 px, 768 px, 1280 px and a TV size (1920x1080 with a coarse pointer), in both colour schemes and with reduced motion. Also by hand once: a screen reader reads the line when it appears, the four choices as one group, and the thanks. Good: the drawer's inventory entry (site.overlay.cloud.must_have_survey) names that spec.
