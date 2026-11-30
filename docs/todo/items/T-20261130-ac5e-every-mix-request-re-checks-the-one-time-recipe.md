---
id: T-20261130-ac5e
title: Every mix request re-checks the one-time recipe import and the flags
area: editor
status: open
priority: normal
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit:
---

Measured on SQLite with an empty library: GET /api/mix runs 23 statements in 5 transactions. Every mixes and requests route calls mix_import.import_recipes and import_cloud_mixes first (cloud_brain/mixes_routes.py store_for, requests_routes.py), which read mix_imports three times and local_recipes once in separate transactions to find nothing new, and store_for runs cloud_gate.require once per flag in FLAGS after the middleware already decided them. Good looks like: one read answers 'anything to import', remembered per workspace until a recipe or cloud mix is written, and the route asks the request's bound flag answers.
