---
id: T-20261207-f20e
title: Remove pass-through wrappers, single-use Protocols, unused options and web shims
area: infra
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

Wrappers that only call another function with the same arguments (billing/live_prices.py:467, business/entitlement_gates.py:40, flags/cloud_gate.py:171, playback/api.py:275, routes/helpers.py:314, lucy/tools.py:233 and 238, lucy/cloud_proposals.py:41, engine_store/facts.py:229); Protocols with one user; keyword options no caller passes (rooms/lifecycle.py:284, render/seam_cache.py:146, render/setmix.py:89, rooms/recap.py:195, rooms/reactions.py:275, planner_core/arc.py:38); web shims views/visualizer/features.ts and source.ts and old-path re-exports (devices/usePlaybackDevice.ts:27, views/Requests.tsx:22, ui/controls.tsx:14, cloud/uploadPage/uploadRun.ts:21, cloud/deviceMusicPlayer.ts:515). Good: each removed or given a reason to stay.
