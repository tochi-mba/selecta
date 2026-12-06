---
id: T-20261129-91b0
title: Delete Cloud Lucy's plain-tools path after one release with no rollback
area: lucy
status: open
priority: normal
who: claude
created: 2026-11-29
source: ADR-0490 task 14 (LR-0490-14); the owner's decision of 2026-11-29 to switch lucy.cloud_plans on for every plan
commit:
---

Cloud Lucy writes plans by default since 2026-11-29 (lucy.cloud_plans). Her six older plain tools are still in the build as the way back for one release. Once a release has gone out and nobody was switched back (no rule on lucy.cloud_plans in the staff console's flag history, and no build ran with -lucy.cloud_plans), delete the old path in one change.

What goes: the plain tools and their table in src/selecta/lucy/cloud_tools.py (TOOLS, run_tool, TITLES, TOOL_SCHEMA_VERSION and the tool functions nothing else calls); TOOL_SPECS, tool_specs, instructions and PROMPT_VERSION in cloud_prompt.py; _model_turns in cloud_turns.py and the weft-is-None branches in cloud_agent.py and cloud_turns.py; builtin_words, follow_ups, _note, _count_of, _songs_in and _error_of in cloud_words.py; the propose_new_mix branch of src/selecta/devstack/lucy_practice.py; the flag lucy.cloud_plans itself, with lucy.cloud_measured no longer needing it.

What stays, because the plan path uses it: CloudCtx and the catalogue helpers of cloud_tools.py that cloud_port.py and cloud_routes.py read (fold, minutes, library_summary, current_recipe, list_mixes, music_artists, _unknown, _current_mix_id, STOP, _WORD).

Tests: every PLAIN_ONLY entry and the plain half of tests/lucy_cloud_paths.py (the cloud_path fixture then has one path and can go), tests/lucy_cloud_plans/flag_off_events.json and the two flag-off tests in tests/test_lucy_cloud_plans.py, the plain-tools run in tests/test_lucy_eval_runner.py, and the old names in tests/lucy_eval/aliases.json. Before deleting a plain-only test, check the plan path has the same cover (saving a change to a mix, a mix changed meanwhile, another person's proposal, edits in the Your mix pane are plain-only today because they script the plain tools by name).

Done when: no code path reads lucy.cloud_plans, docs/flags.md has no such flag, ADR-0490 task 14 is marked Implemented with the commit, and CI is green.

2026-12-06: Checked in the to-do clear (lane lucy): the condition is not met, so nothing was deleted. lucy.cloud_plans has been default on since 2026-11-29 (git log -S on src/selecta/flags/lucy.json), but no release has gone out since: the repo has no release tag and production is asleep until launch, so no release ran with the plan path alone and the staff console's flag history has nothing to show yet. Do it after the first production release that has no rule on lucy.cloud_plans and no -lucy.cloud_plans build.
