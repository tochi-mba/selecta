---
id: T-20261207-5b30
title: Python catch-alls that return a default: log, narrow or say why
area: infra
status: done
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: fb90059d0
---

175 except blocks return a default (19 catch Exception) and 45 more continue; 4 of 15 sampled hide a real failure (analysis/vocal_sense.py:45, library/scan.py:103, business/workspace_routes.py:143, hosted_timeline.py:103). begin_nested() followed by `except Exception` turns any database error into 'no table'. Good: each logs, narrows or says why; the partial-schema fallbacks narrow to a missing table as playback/zones.py:264 does (Desktop creates tables lazily, so the fallback stays); savepoints for insert races stay; a guard requires a log call or a reason.

2026-12-07: Missing-table fallbacks after begin_nested share persistence.missing_table and log other faults; the four sampled catch-alls and the playlog venue roles log; zone clock narrows to HoursError; test_smell_guards fails on an unexplained blind except returning a default (no existing exceptions needed). Passed: test_smell_guards, test_business_workspace_routes, test_business_content_sheet_planner, test_business_zone_sessions, test_bz_licensing_routes, test_hosted_brain, test_business_rooms_social, test_cloud_api_import_weight, test_bz_playlog, test_scan, test_lucy_page_jobs, test_hosted_stems, test_business_zone_speaker_guards.
