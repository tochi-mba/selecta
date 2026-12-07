---
id: T-20261207-f20e
title: Remove pass-through wrappers, single-use Protocols, unused options and web shims
area: infra
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: f7c05ed19
---

Wrappers that only call another function with the same arguments (billing/live_prices.py:467, business/entitlement_gates.py:40, flags/cloud_gate.py:171, playback/api.py:275, routes/helpers.py:314, lucy/tools.py:233 and 238, lucy/cloud_proposals.py:41, engine_store/facts.py:229); Protocols with one user; keyword options no caller passes (rooms/lifecycle.py:284, render/seam_cache.py:146, render/setmix.py:89, rooms/recap.py:195, rooms/reactions.py:275, planner_core/arc.py:38); web shims views/visualizer/features.ts and source.ts and old-path re-exports (devices/usePlaybackDevice.ts:27, views/Requests.tsx:22, ui/controls.tsx:14, cloud/uploadPage/uploadRun.ts:21, cloud/deviceMusicPlayer.ts:515). Good: each removed or given a reason to stay.

2026-12-07: Removed: zone_holder, the music_ids closure, lucy.tools family_of/title_of, facts._refuse, cloud_proposals._iso, the _with_first_room twin (one public name), admin.actions.Fence (uses work.store.TermFence). Options removed: end_room reason, publish_seam_render spec_version, render_set resolver (and its plumbing in setmix), build_missing newest, loved_songs limit, feasible_curve preset. Kept, with reasons: live_prices.current (reads whatever use() put in place, docstring says so); entitlement_gates.org_for (11 callers, hides building SqlFacts); recipes FindRoom/StyleFit/ContextBonus (name the call signature every recipe implements); deletion_effects LedgerWriter/IdentityDeleter (implementations live in other modules and are injected by cli and maintain). Web shims done in T-20261207-7936. Passed: test_setmix, test_product, test_cloud_admin_propagation, test_cloud_rooms_social, test_roomsocial_recap_title, test_phase6_seam_cache_and_notices, test_cloud_brain_facts, test_request_routes; ruff.
